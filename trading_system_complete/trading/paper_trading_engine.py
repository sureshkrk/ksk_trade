"""
Paper Trading Engine
=====================
Simulates NIFTY Futures trading using live prices from RealtimeEngine and
signals from SignalEngine.  All trades are recorded in trade_execution_log
with strategy_name = 'PAPER_TRADING'.

Rules:
  • 1 lot = 65 units (NIFTY NFO lot size, revised 2025)
  • At most 1 open position at a time (keeps things simple & risk-controlled)
  • SL  = entry ± 1.5 × ATR
  • TGT = entry ± 2.5 × ATR   (R:R ≈ 1.67)
  • Auto square-off at 15:20 IST
  • Flip on opposite signal (close current, open new)

Usage:
    from trading.paper_trading_engine import paper_engine
    paper_engine.start()
    paper_engine.on_tick(price, signal_dict)   # call every ~1-2 s
    status = paper_engine.status()
"""

import threading
import sys
import os
from datetime import datetime, date, time as dt_time
from loguru import logger
import pytz

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from utils.database import db
from utils.notification_service import notify
from config.settings import config
from utils.zerodha_client import zerodha_client

IST           = pytz.timezone("Asia/Kolkata")
SQUAREOFF     = dt_time(15, 20)          # 3:20 PM
LOT_SIZE      = 65                       # NIFTY Futures lot size (changed from 75 → 65 in 2025)
MIN_CONF      = 62                       # minimum confidence to open a new trade
EXIT_CONF_MIN = 54                       # minimum confidence to EXIT an opposite trade
SL_MULTIPLIER = 1.5                      # initial SL = entry ± 1.5 × ATR
TG_MULTIPLIER = 2.5                      # target   = entry ± 2.5 × ATR  (R:R ≈ 1.67)
TRAIL_MULT    = 1.2                      # trailing SL kept 1.2 × ATR behind peak price
FALLBACK_ATR  = 60.0                     # ₹60 fallback ATR when not available


class _PaperTradingEngine:

    def __init__(self):
        self._lock           = threading.Lock()
        self.is_active       = False
        self.initial_capital = 500_000.0    # ₹5 lakhs default
        self.capital         = 500_000.0    # tracks current balance
        self._open: list     = []           # max 1 item in practice
        self._closed_today: list = []
        self._squaredoff     = False        # flag: EOD square-off done today
        self._last_sq_date   = None         # date of last EOD square-off
        self.mode            = "PAPER"      # PAPER or LIVE; strategy logic stays identical
        self._load_capital()

    # ─────────────────────────────────────────────────────────────────────────
    # Public
    # ─────────────────────────────────────────────────────────────────────────

    def start(self, mode: str = "PAPER"):
        with self._lock:
            req_mode = (mode or "PAPER").upper()
            if req_mode not in ("PAPER", "LIVE"):
                raise ValueError("mode must be PAPER or LIVE")

            if req_mode == "LIVE" and not zerodha_client.is_connected:
                raise RuntimeError("LIVE mode requires Zerodha connection")

            self.mode = req_mode
            self.is_active = True
            # Reset closed_today if we're starting on a new calendar day
            today = date.today()
            if self._last_sq_date != today:
                self._closed_today = []
                self._squaredoff   = False
            self._load_capital()
        logger.info(
            f"PaperTradingEngine: STARTED mode={self.mode} "
            f"(capital ₹{self.capital:,.0f})"
        )

    def stop(self):
        with self._lock:
            self.is_active = False
            self._squareoff_all("MANUAL_STOP")
        logger.info("PaperTradingEngine: STOPPED")

    def on_tick(self, price: float, signal: dict | None = None):
        """
        Call every ~1-2 seconds with latest NIFTY price.
        Checks SL/TGT → then processes new signal.
        """
        if not self.is_active or price <= 0:
            return
        with self._lock:
            now = datetime.now(IST)
            # Auto square-off at 3:20 PM (once per day)
            if now.time() >= SQUAREOFF and not self._squaredoff:
                self._squareoff_all("EOD_SQUAREOFF")
                self._squaredoff   = True
                self._last_sq_date = now.date()
                # Populate trackers in background to avoid blocking tick loop
                import threading as _th
                _th.Thread(target=self._update_daily_trackers,
                           args=(now.date(),), daemon=True).start()
                return
            # Reset squaredoff flag the next day
            if now.date() != self._last_sq_date and self._squaredoff:
                self._squaredoff = False
                self._closed_today = []
            # Check SL / Target / Trailing-SL on all open positions
            self._check_exits(price)
            # Confidence-based exit: close (don't open reverse) when soft reversal fires
            # Threshold deliberately below MIN_CONF so a 54-61% opposite signal closes
            # the current trade without immediately opening a counter-trade.
            if signal and self._open:
                sig_dir = signal.get("signal")
                conf    = signal.get("confidence", 0)
                if sig_dir not in (None, "HOLD") and conf >= EXIT_CONF_MIN:
                    for pos in list(self._open):
                        if pos["direction"] != sig_dir:
                            self._close(pos, price, f"REVERSAL_CONF_{conf}")
                            self._open.remove(pos)
            # Process incoming signal (open new position only if conf >= MIN_CONF)
            if signal and signal.get("signal") in ("BUY", "SELL"):
                self._on_signal(price, signal, now)

    def status(self) -> dict:
        """Thread-safe snapshot."""
        with self._lock:
            open_pos  = [dict(p) for p in self._open]
            closed    = [dict(p) for p in self._closed_today]
        from trading.realtime_engine import realtime_engine
        cur = realtime_engine.current_price or 0.0
        # Stamp unrealized_pnl on each open position dict so the UI can display it
        for p in open_pos:
            p["unrealized_pnl"] = round(self._calc_unrealized(p, cur), 2)
        unrealized = sum(p["unrealized_pnl"] for p in open_pos)
        realized   = sum(p.get("pnl", 0.0) for p in closed)
        return {
            "is_active":      self.is_active,
            "mode":           self.mode,
            "capital":        round(self.capital, 2),
            "initial_capital": round(self.initial_capital, 2),
            "open_count":     len(open_pos),
            "closed_today":   len(closed),
            "realized_pnl":   round(realized, 2),
            "unrealized_pnl": round(unrealized, 2),
            "total_pnl":      round(realized + unrealized, 2),
            "open_positions": open_pos,
        }

    def today_trades(self) -> list:
        with self._lock:
            return [dict(p) for p in self._closed_today]

    # ─────────────────────────────────────────────────────────────────────────
    # Internal
    # ─────────────────────────────────────────────────────────────────────────

    def _load_capital(self):
        """Set initial capital from:
           1. Zerodha live margin  (LIVE mode, if connected & >= ₹1 lakh)
           2. user_master DB setting
           3. config.trading.default_capital  (.env DEFAULT_CAPITAL)
           4. Hardcoded fallback ₹5 lakhs
        """
        # Priority 1: Zerodha live margin — paper trading mirrors real account balance
        try:
            from utils.zerodha_client import zerodha_client
            if zerodha_client.is_connected:
                margins = zerodha_client.get_margins()
                if margins and "equity" in margins:
                    net = float(margins["equity"]["available"]["live_balance"])
                    # Only adopt live balance if it's enough for at least 1 NIFTY lot
                    if net >= 100_000:
                        self.initial_capital = net
                        self.capital         = net
                        logger.info(f"PaperEngine: capital set from Zerodha margin ₹{net:,.0f}")
                        return
        except Exception:
            pass
        # Priority 2: per-user DB setting
        try:
            rows = db.execute_query(
                "SELECT default_capital FROM user_master WHERE user_id=1 LIMIT 1"
            )
            if rows and rows[0].get("default_capital"):
                cap = float(rows[0]["default_capital"])
                if cap > 0:
                    self.initial_capital = cap
                    self.capital         = cap
                    return
        except Exception:
            pass
        # Priority 3: .env / config setting (DEFAULT_CAPITAL)
        try:
            cfg_cap = float(config.trading.default_capital)
            if cfg_cap > 0:
                self.initial_capital = cfg_cap
                self.capital         = cfg_cap
                logger.info(f"PaperEngine: capital set from config ₹{cfg_cap:,.0f}")
        except Exception:
            pass

    @staticmethod
    def _calc_brokerage(entry_price: float, exit_price: float, qty: int) -> dict:
        """
        Zerodha NIFTY Futures charges (2024 rates).

        Brokerage    : ₹20 flat per leg × 2 legs = ₹40
        STT          : 0.0125% on sell-side turnover (sell leg only)
        Exchange(NSE): 0.0019% on total turnover
        SEBI         : ₹10 per crore = 0.000001 × turnover
        Stamp duty   : 0.002% on buy-side value (buy leg only)
        GST          : 18% on (brokerage + exchange + SEBI), NOT on STT/stamp
        """
        brokerage  = 20.0 * 2                                  # ₹40 round-trip
        turnover   = (entry_price + exit_price) * qty
        buy_val    = entry_price * qty
        sell_val   = exit_price  * qty
        stt        = round(sell_val  * 0.000125,  2)           # 0.0125% sell side
        exchange   = round(turnover  * 0.000019,  2)           # 0.0019%
        sebi       = round(turnover  * 0.000001,  2)           # ₹10 / crore
        stamp      = round(buy_val   * 0.00002,   2)           # 0.002% buy side
        gst        = round((brokerage + exchange + sebi) * 0.18, 2)
        total      = round(brokerage + stt + exchange + sebi + stamp + gst, 2)
        return {"brokerage": brokerage, "stt": stt, "exchange": exchange,
                "sebi": sebi, "stamp": stamp, "gst": gst, "total": total}

    @staticmethod
    def _calc_unrealized(pos: dict, cur_price: float) -> float:
        if not cur_price:
            return 0.0
        if pos["direction"] == "BUY":
            return (cur_price - pos["entry_price"]) * pos["qty"]
        return (pos["entry_price"] - cur_price) * pos["qty"]

    def _on_signal(self, price: float, signal: dict, now: datetime):
        direction = signal["signal"]   # "BUY" or "SELL"
        conf      = signal.get("confidence", 50)
        atr       = signal.get("atr") or FALLBACK_ATR

        if conf < MIN_CONF:
            return

        # Close any opposite position first (flip)
        opposite  = [p for p in self._open if p["direction"] != direction]
        for pos in list(opposite):
            self._close(pos, price, "SIGNAL_FLIP")
            self._open.remove(pos)

        # No stacking: skip if same-direction position already open
        if any(p["direction"] == direction for p in self._open):
            return

        # Max daily loss guard — block new entries once the daily loss ceiling is hit
        try:
            max_loss_pct = config.trading.max_daily_loss   # e.g. 5.0 = 5 %
            max_loss_rs  = self.initial_capital * max_loss_pct / 100
            realized_pnl = sum(p.get("net_pnl", 0.0) for p in self._closed_today)
            if realized_pnl <= -max_loss_rs:
                logger.warning(
                    f"PaperEngine: max daily loss ₹{max_loss_rs:,.0f} reached "
                    f"(lost ₹{abs(realized_pnl):,.0f}) — no new {direction} entry"
                )
                return
        except Exception:
            pass

        # Capital / margin check
        notional = price * LOT_SIZE
        margin   = notional * 0.20          # NIFTY futures ~20% margin
        if margin > self.capital * 0.8:     # leave 20% buffer
            if self.mode == "LIVE":
                logger.warning(f"PaperEngine LIVE: insufficient capital for new trade (need ~₹{margin:,.0f})")
                return
            else:
                logger.warning(
                    f"PaperEngine PAPER: margin check advisory — need ~₹{margin:,.0f}, "
                    f"have ₹{self.capital:,.0f} (proceeding in paper mode)"
                )

        if direction == "BUY":
            sl  = round(price - atr * SL_MULTIPLIER, 2)
            tgt = round(price + atr * TG_MULTIPLIER, 2)
        else:
            sl  = round(price + atr * SL_MULTIPLIER, 2)
            tgt = round(price - atr * TG_MULTIPLIER, 2)

        # Compute 15-minute time bucket (e.g. 09:15, 09:30 … 15:15)
        slot_mins = (now.hour * 60 + now.minute) // 15 * 15
        time_slot = f"{slot_mins // 60:02d}:{slot_mins % 60:02d}"

        pos = {
            "id":           int(now.timestamp()),
            "direction":    direction,
            "entry_price":  round(price, 2),
            "qty":          LOT_SIZE,
            "sl":           sl,            # initial SL — fixed, used as hard floor
            "target":       tgt,
            "trailing_sl":  sl,            # moves toward entry/profit as price advances
            "peak_price":   round(price, 2),# best price seen (high for BUY, low for SELL)
            "atr":          atr,
            "initial_risk": round(abs(price - sl), 2),
            "entry_time":   now.isoformat(),
            "confidence":   conf,
            "model_ver":    signal.get("model_ver", "RULE_BASED"),
            "tier":         signal.get("tier", "RULE_BASED"),
            "time_slot":    time_slot,
            "exec_mode":    self.mode,
            "entry_order_id": None,
            "exit_order_id":  None,
            "pnl":          0.0,
            "net_pnl":      0.0,
            "brokerage":    0.0,
        }

        if self.mode == "LIVE":
            try:
                entry_oid = self._place_live_order(direction, LOT_SIZE)
                pos["entry_order_id"] = entry_oid
            except Exception as e:
                logger.warning(f"PaperEngine LIVE entry failed: {e}")
                return

        self._open.append(pos)
        self._db_open(pos)
        logger.info(
            f"PAPER {direction}: entry={price:.2f} SL={sl} TGT={tgt} "
            f"qty={LOT_SIZE} conf={conf}% [{signal.get('tier','')}']"
        )
        # Fire notification in background
        try:
            notify.trade_open(
                direction=direction, entry_price=price,
                sl=sl, target=tgt, qty=LOT_SIZE,
                confidence=conf, mode="PAPER",
                tier=signal.get("tier", "RULE_BASED"),
            )
        except Exception:
            pass

    def _check_exits(self, price: float):
        still_open = []
        for pos in self._open:
            # Advance trailing SL before checking exit conditions
            self._update_trailing_sl(pos, price)
            tsl = pos["trailing_sl"]
            hit = None
            if pos["direction"] == "BUY":
                if price <= tsl:
                    hit = "SL_HIT" if tsl <= pos["sl"] else "TRAILING_SL_HIT"
                elif price >= pos["target"]:
                    hit = "TARGET_HIT"
            else:
                if price >= tsl:
                    hit = "SL_HIT" if tsl >= pos["sl"] else "TRAILING_SL_HIT"
                elif price <= pos["target"]:
                    hit = "TARGET_HIT"
            if hit:
                self._close(pos, price, hit)
            else:
                still_open.append(pos)
        self._open = still_open

    def _update_trailing_sl(self, pos: dict, price: float):
        """
        Trail the stop loss as price advances in our favour.
        For BUY:  trailing_sl = max_price_seen - TRAIL_MULT × ATR  (only moves up)
        For SELL: trailing_sl = min_price_seen + TRAIL_MULT × ATR  (only moves down)
        """
        atr        = pos.get("atr", FALLBACK_ATR) or FALLBACK_ATR
        risk       = max(pos.get("initial_risk", 0.0) or 0.0, 0.01)
        entry      = pos.get("entry_price", price)
        conf       = float(pos.get("confidence", 50) or 50)

        if pos["direction"] == "BUY":
            favorable = price - entry
        else:
            favorable = entry - price
        r_mult = favorable / risk

        # Once trade reaches 1R, lock to break-even; after 1.8R tighten trailing.
        if r_mult >= 1.0:
            if pos["direction"] == "BUY":
                breakeven_sl = round(entry + max(0.1 * risk, 0.2), 2)
                if breakeven_sl > pos["trailing_sl"]:
                    pos["trailing_sl"] = breakeven_sl
            else:
                breakeven_sl = round(entry - max(0.1 * risk, 0.2), 2)
                if breakeven_sl < pos["trailing_sl"]:
                    pos["trailing_sl"] = breakeven_sl

        dynamic_trail_mult = TRAIL_MULT
        if r_mult >= 1.8:
            dynamic_trail_mult = 0.9
        if conf >= 80 and r_mult >= 1.2:
            dynamic_trail_mult = min(dynamic_trail_mult, 0.8)

        trail_dist = atr * dynamic_trail_mult
        if pos["direction"] == "BUY":
            if price > pos["peak_price"]:
                pos["peak_price"] = price
            new_tsl = round(pos["peak_price"] - trail_dist, 2)
            if new_tsl > pos["trailing_sl"]:   # only move SL up, never down
                logger.debug(
                    f"TSL BUY ↑ {pos['trailing_sl']:.2f}→{new_tsl:.2f} "
                    f"(peak={pos['peak_price']:.2f} atr={atr})"
                )
                pos["trailing_sl"] = new_tsl
        else:  # SELL
            if price < pos["peak_price"]:
                pos["peak_price"] = price
            new_tsl = round(pos["peak_price"] + trail_dist, 2)
            if new_tsl < pos["trailing_sl"]:   # only move SL down, never up
                logger.debug(
                    f"TSL SELL ↓ {pos['trailing_sl']:.2f}→{new_tsl:.2f} "
                    f"(trough={pos['peak_price']:.2f} atr={atr})"
                )
                pos["trailing_sl"] = new_tsl

    def _close(self, pos: dict, exit_price: float, reason: str):
        if self.mode == "LIVE":
            try:
                exit_side = "SELL" if pos["direction"] == "BUY" else "BUY"
                pos["exit_order_id"] = self._place_live_order(exit_side, pos["qty"])
            except Exception as e:
                logger.warning(f"PaperEngine LIVE exit failed: {e}")

        if pos["direction"] == "BUY":
            pts = exit_price - pos["entry_price"]
        else:
            pts = pos["entry_price"] - exit_price
        gross_pnl = round(pts * pos["qty"], 2)

        # Deduct realistic Zerodha charges
        charges   = self._calc_brokerage(pos["entry_price"], exit_price, pos["qty"])
        net_pnl   = round(gross_pnl - charges["total"], 2)

        pos["exit_price"]      = round(exit_price, 2)
        pos["exit_reason"]     = reason
        pos["exit_time"]       = datetime.now(IST).isoformat()
        pos["pnl"]             = gross_pnl
        pos["pnl_points"]      = round(pts, 2)
        pos["brokerage"]       = charges["total"]
        pos["stt"]             = charges["stt"]
        pos["net_pnl"]         = net_pnl

        self._closed_today.append(pos)
        self.capital = round(self.capital + net_pnl, 2)   # capital reduced by charges
        self._db_close(pos)

        emoji = "✅" if net_pnl >= 0 else "❌"
        logger.info(
            f"{emoji} PAPER CLOSE ({reason}): "
            f"{pos['direction']} {pos['entry_price']} → {exit_price:.2f} "
            f"Gross ₹{gross_pnl:+,.0f}  Charges ₹{charges['total']:,.0f}  "
            f"Net ₹{net_pnl:+,.0f} | Capital ₹{self.capital:,.0f}"
        )
        try:
            notify.trade_close(
                direction=pos["direction"],
                entry_price=pos["entry_price"],
                exit_price=exit_price,
                pnl_rs=net_pnl,
                reason=reason,
                mode="PAPER",
            )
        except Exception:
            pass

    def _update_daily_trackers(self, trade_date):
        """
        Runs after EOD square-off.  Aggregates today's closed paper trades and:
          1. Upserts model_strategy_daily_performance  (per model × strategy × time_slot)
          2. Upserts best_time_strategy_tracker        (per time_slot summary)
          3. Upserts strategy_performance_summary      (cumulative paper-trading totals)
        """
        try:
            from datetime import datetime as _dt
            trades = list(self._closed_today)
            if not trades:
                return

            # ── 1. model_strategy_daily_performance ──────────────────────────
            from collections import defaultdict
            buckets: dict = defaultdict(list)
            for t in trades:
                key = (
                    t.get("model_ver", "RULE_BASED"),
                    "PAPER_TRADING",
                    t.get("time_slot", "UNKNOWN"),
                )
                buckets[key].append(t)

            for (model, strategy, slot), ts in buckets.items():
                wins     = sum(1 for t in ts if t.get("net_pnl", t["pnl"]) >= 0)
                losses   = len(ts) - wins
                wr       = round(wins / len(ts) * 100, 2)
                gpnls    = [t["pnl"]                           for t in ts]
                npnls    = [t.get("net_pnl", t["pnl"])        for t in ts]
                confs    = [t.get("confidence", 0)             for t in ts]
                # hold duration in minutes
                hold_m = []
                for t in ts:
                    try:
                        et = _dt.fromisoformat(t["entry_time"])
                        xt = _dt.fromisoformat(t["exit_time"])
                        hold_m.append((xt - et).total_seconds() / 60)
                    except Exception:
                        pass

                db.execute_update("""
                    INSERT INTO model_strategy_daily_performance
                        (trade_date, model_name, strategy_name, time_slot,
                         trades, wins, losses, win_rate,
                         avg_gross_pnl, avg_net_pnl,
                         total_gross_pnl, total_net_pnl,
                         avg_confidence, avg_hold_minutes, updated_at)
                    VALUES (%s,%s,%s,%s, %s,%s,%s,%s, %s,%s, %s,%s, %s,%s, NOW())
                    ON CONFLICT (trade_date, model_name, strategy_name, time_slot)
                    DO UPDATE SET
                        trades          = EXCLUDED.trades,
                        wins            = EXCLUDED.wins,
                        losses          = EXCLUDED.losses,
                        win_rate        = EXCLUDED.win_rate,
                        avg_gross_pnl   = EXCLUDED.avg_gross_pnl,
                        avg_net_pnl     = EXCLUDED.avg_net_pnl,
                        total_gross_pnl = EXCLUDED.total_gross_pnl,
                        total_net_pnl   = EXCLUDED.total_net_pnl,
                        avg_confidence  = EXCLUDED.avg_confidence,
                        avg_hold_minutes= EXCLUDED.avg_hold_minutes,
                        updated_at      = NOW()
                """, (
                    trade_date, model, strategy, slot,
                    len(ts), wins, losses, wr,
                    round(sum(gpnls) / len(gpnls), 2), round(sum(npnls) / len(npnls), 2),
                    round(sum(gpnls), 2),               round(sum(npnls), 2),
                    round(sum(confs) / len(confs), 2)  if confs  else None,
                    round(sum(hold_m) / len(hold_m), 2) if hold_m else None,
                ))

            # ── 2. best_time_strategy_tracker ────────────────────────────────
            slot_buckets: dict = defaultdict(list)
            for t in trades:
                slot_buckets[t.get("time_slot", "UNKNOWN")].append(t)

            for slot, ts in slot_buckets.items():
                wins = sum(1 for t in ts if t.get("net_pnl", t["pnl"]) >= 0)
                wr   = round(wins / len(ts), 4)
                avg  = round(sum(t.get("net_pnl", t["pnl"]) for t in ts) / len(ts), 2)
                # best model by win rate in this slot
                model_stats: dict = defaultdict(lambda: {"w": 0, "n": 0})
                for t in ts:
                    mv = t.get("model_ver", "RULE_BASED")
                    model_stats[mv]["n"] += 1
                    if t.get("net_pnl", t["pnl"]) >= 0:
                        model_stats[mv]["w"] += 1
                best_m     = max(model_stats, key=lambda m: model_stats[m]["w"] / max(model_stats[m]["n"], 1))
                best_m_acc = round(model_stats[best_m]["w"] / max(model_stats[best_m]["n"], 1), 4)

                db.execute_update("""
                    INSERT INTO best_time_strategy_tracker
                        (evaluation_date, time_slot, trades_in_slot, wins_in_slot,
                         avg_pnl_in_slot, win_rate_in_slot,
                         best_strategy, best_model, best_model_accuracy,
                         is_recommended_time, sample_size)
                    VALUES (%s,%s,%s,%s,%s,%s,'PAPER_TRADING',%s,%s,%s,%s)
                    ON CONFLICT DO NOTHING
                """, (
                    trade_date, slot, len(ts), wins, avg, wr,
                    best_m, best_m_acc, wr >= 0.55, len(ts),
                ))

            # ── 3. strategy_performance_summary (cumulative totals) ──────────
            total    = len(trades)
            won      = sum(1 for t in trades if t.get("net_pnl", t["pnl"]) >= 0)
            lost     = total - won
            all_pnl  = [t.get("net_pnl", t["pnl"]) for t in trades]
            win_pnl  = [p for p in all_pnl if p >= 0]
            loss_pnl = [p for p in all_pnl if p < 0]
            wr_pct   = round(won / total * 100, 2)
            avg_win  = round(sum(win_pnl) / len(win_pnl), 2) if win_pnl else 0
            avg_loss = round(sum(loss_pnl) / len(loss_pnl), 2) if loss_pnl else 0

            db.execute_update("""
                INSERT INTO strategy_performance_summary
                    (strategy_id, strategy_name, total_trades, winning_trades,
                     losing_trades, win_rate_percent, avg_profit_points, avg_loss_points,
                     last_updated)
                SELECT 1, 'PAPER_TRADING', %s, %s, %s, %s, %s, %s, NOW()
                WHERE NOT EXISTS (
                    SELECT 1 FROM strategy_master WHERE strategy_id = 1
                )
                ON CONFLICT (strategy_id) DO UPDATE SET
                    total_trades     = strategy_performance_summary.total_trades    + EXCLUDED.total_trades,
                    winning_trades   = strategy_performance_summary.winning_trades  + EXCLUDED.winning_trades,
                    losing_trades    = strategy_performance_summary.losing_trades   + EXCLUDED.losing_trades,
                    win_rate_percent = EXCLUDED.win_rate_percent,
                    avg_profit_points= EXCLUDED.avg_profit_points,
                    avg_loss_points  = EXCLUDED.avg_loss_points,
                    last_updated     = NOW()
            """, (total, won, lost, wr_pct, avg_win, avg_loss))

            logger.info(
                f"PaperEngine: EOD trackers updated — {total} trades, "
                f"{len(buckets)} model/strategy/slot combos"
            )
        except Exception as e:
            logger.warning(f"PaperEngine: _update_daily_trackers failed — {e}")

    def _squareoff_all(self, reason: str):
        from trading.realtime_engine import realtime_engine
        price = realtime_engine.current_price
        if not price:
            return
        for pos in list(self._open):
            self._close(pos, price, reason)
        self._open = []

    # ── DB persistence ────────────────────────────────────────────────────

    def _db_open(self, pos: dict):
        try:
            db.execute_update("""
                INSERT INTO trade_execution_log
                    (trade_time, signal_time, strategy_name,
                     trade_direction, entry_price, quantity,
                     sl_price, target_price, trailing_sl,
                     confidence_score, model_version, time_slot, trade_status)
                 VALUES (NOW(), NOW(), %s,
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, 'OPEN')
            """, (
                 "LIVE_TRADING" if pos.get("exec_mode") == "LIVE" else "PAPER_TRADING",
                pos["direction"], pos["entry_price"], pos["qty"],
                pos["sl"],        pos["target"],
                pos.get("trailing_sl", pos["sl"]),
                pos["confidence"], pos["model_ver"],
                pos.get("time_slot"),
            ))
        except Exception as e:
            logger.warning(f"PaperEngine: DB open trade failed — {e}")

    def _db_close(self, pos: dict):
        # Max Favourable Excursion: best unrealised profit reached during the trade
        pk = pos.get("peak_price", pos["entry_price"])
        if pos["direction"] == "BUY":
            mfe = round(pk - pos["entry_price"], 2)
        else:
            mfe = round(pos["entry_price"] - pk, 2)
        trade_id = None
        strategy_name = "LIVE_TRADING" if pos.get("exec_mode") == "LIVE" else "PAPER_TRADING"
        try:
            rows = db.execute_query("""
                UPDATE trade_execution_log SET
                    exit_price               = %s,
                    pnl_points               = %s,
                    trailing_sl              = %s,
                    max_favourable_excursion = %s,
                    brokerage_charge         = %s,
                    stt_charge               = %s,
                    net_pnl                  = %s,
                    trade_status             = 'CLOSED',
                    exit_reason              = %s,
                    updated_at               = NOW()
                WHERE ctid IN (
                    SELECT ctid FROM trade_execution_log
                                        WHERE strategy_name   = %s
                      AND trade_status    = 'OPEN'
                      AND trade_direction = %s
                      AND entry_price     = %s
                      AND DATE(trade_time) = CURRENT_DATE
                    ORDER BY trade_time ASC
                    LIMIT 1
                )
                RETURNING trade_id
            """, (
                pos["exit_price"], pos.get("pnl_points", 0),
                pos.get("trailing_sl", pos.get("sl")), mfe,
                pos.get("brokerage", 0), pos.get("stt", 0), pos.get("net_pnl", 0),
                pos["exit_reason"], strategy_name, pos["direction"], pos["entry_price"],
            ))
            if rows:
                trade_id = rows[0]["trade_id"] if isinstance(rows[0], dict) else rows[0][0]
        except Exception as e:
            logger.warning(f"PaperEngine: DB close trade failed — {e}")

        # Trigger post-trade analysis in background (non-blocking)
        if trade_id:
            try:
                from utils.trade_analyzer import trade_analyzer
                trade_analyzer.trigger_async(int(trade_id))
            except Exception as e:
                logger.debug(f"PaperEngine: analysis trigger failed — {e}")

    def _resolve_live_tradingsymbol(self) -> tuple[str, str]:
        """Resolve nearest active NIFTY futures instrument for live execution."""
        rows = db.execute_query("""
            SELECT tradingsymbol, COALESCE(exchange, 'NFO') AS exchange
            FROM instrument_master
            WHERE is_active = TRUE
              AND COALESCE(underlying, symbol, name) ILIKE 'NIFTY%'
              AND instrument_type IN ('FUT', 'FUTIDX')
              AND expiry_date >= CURRENT_DATE
            ORDER BY expiry_date ASC
            LIMIT 1
        """)
        if not rows:
            raise RuntimeError("No active NIFTY futures instrument in instrument_master")
        row = rows[0]
        return row.get("tradingsymbol"), row.get("exchange") or "NFO"

    def _place_live_order(self, side: str, qty: int) -> str:
        """Place live market order on Zerodha for NIFTY futures."""
        if not zerodha_client.is_connected:
            raise RuntimeError("Zerodha not connected")
        symbol, exchange = self._resolve_live_tradingsymbol()
        return zerodha_client.place_order(
            tradingsymbol=symbol,
            exchange=exchange,
            transaction_type=side,
            quantity=int(qty),
            product="MIS",
            order_type="MARKET",
            validity="DAY",
        )


# ── Public singleton ──────────────────────────────────────────────────────────
paper_engine = _PaperTradingEngine()
