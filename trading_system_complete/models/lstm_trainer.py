"""
LSTM Trainer for NIFTY Trading Signals
=======================================
Trains a bi-directional LSTM classifier on 3-min candle sequences.

Architecture:
  Input : (batch, SEQ_LEN=20, n_features)  →  last 20 candles
  Layer1: LSTM(128, bidirectional=True)     →  hidden state concat
  Drop1 : Dropout(0.30)
  Layer2: LSTM(64,  bidirectional=False)    →  final hidden state
  Drop2 : Dropout(0.20)
  FC1   : Linear(128→64) + ReLU
  FC2   : Linear(64→2)  (BUY / HOLD)

Target:
  1  if 5-candle forward return > +0.3%    (≈ +15 pts on NIFTY)
  0  otherwise

GPU:
  Runs on CUDA if available (T1200 / any Nvidia card), else CPU.
  Uses float16 automatic mixed precision on GPU.

Why LSTM + tree models?
  Tree models (XGB/LGBM/RF) capture feature importance at a snapshot.
  LSTM captures temporal patterns (trend persistence, volatility bursts,
  opening-range momentum) that trees miss.

Output saved to models/saved/lstm_model.pt  (torch state_dict)
Also saved in the standard dict format:
  {model, scaler, feature_columns, metrics, trained_at}
→ best_model.pkl will be overwritten only if LSTM wins by F1.
"""

import os
import sys
import json
import numpy as np
import pandas as pd
import joblib
from datetime import datetime
from loguru import logger

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

_SAVED_DIR = os.path.join(os.path.dirname(__file__), 'saved')

# ── Training hyper-parameters ──────────────────────────────────────────────────
SEQ_LEN      = 20        # look-back window: 20 × 3-min = 1 hour of context
HIDDEN_SIZE  = 128       # LSTM hidden units (1st layer, bidirectional)
HIDDEN_SIZE2 = 64        # LSTM hidden units (2nd layer)
FC_SIZE      = 64        # fully-connected hidden size
DROPOUT      = 0.30
DROPOUT2     = 0.20
BATCH_SIZE   = 128
EPOCHS       = 50
LR           = 1e-3
EARLY_STOP   = 8         # patience for early stopping
FWD_CANDLES  = 5         # candles ahead for return label
FWD_THRESH   = 0.003     # +0.3% threshold for label=1
MAX_FEATURES = 80        # keep only top-80 most-complete features


class LSTMTradingClassifier:
    """
    PyTorch LSTM model trained on time-ordered candle sequences.
    Gracefully skips if PyTorch is not installed.
    """

    def __init__(self):
        self._available = self._check_torch()
        if self._available:
            import torch
            self.device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
            logger.info(f'LSTMTradingClassifier using device: {self.device}')
            if self.device.type == 'cuda':
                logger.info(f'  GPU: {torch.cuda.get_device_name(0)} | '
                            f'VRAM: {torch.cuda.get_device_properties(0).total_memory/1e9:.1f} GB')

    # ─────────────────────────────────────────────────────────────────────────

    def _check_torch(self) -> bool:
        try:
            import torch  # noqa
            return True
        except ImportError:
            logger.warning(
                'PyTorch not installed — LSTM model skipped. '
                'Install: pip install torch --index-url https://download.pytorch.org/whl/cu121'
            )
            return False

    # ── Data preparation ──────────────────────────────────────────────────────

    def prepare_sequences(
        self,
        df: pd.DataFrame,
    ):
        """
        Convert a flat DataFrame into (X_seq, y) tensors for LSTM training.

        Returns:
            X  : np.ndarray  shape (n_samples, SEQ_LEN, n_features)
            y  : np.ndarray  shape (n_samples,)
            feature_cols : list[str]
        """
        from sklearn.preprocessing import StandardScaler

        EXCLUDE = {
            'id', 'candle_time', 'created_at',
            'trade_outcome', 'pnl_points', 'pnl_percent', 'prediction_correct',
            'error_type', 'regime_change_flag_exit',
            'signal_direction', 'signal_confidence', 'model_prediction',
            'model_probability', 'recommended_strike', 'recommended_option_type',
            'recommended_expiry', 'entry_price_expected', 'stop_loss_expected',
            'target_expected', 'trailing_sl_points', 'execution_latency_ms',
            'slippage_points', 'slippage_percent', 'execution_quality_score',
        }

        df = df.sort_values('candle_time').reset_index(drop=True)

        # Forward return label
        df['_fwd_ret'] = df['close_price'].shift(-FWD_CANDLES) / df['close_price'] - 1
        df['target']   = (df['_fwd_ret'] > FWD_THRESH).astype(int)

        # Keep only numeric, non-excluded, non-constant columns
        numeric = df.drop(columns=[c for c in EXCLUDE if c in df.columns], errors='ignore')
        numeric = numeric.select_dtypes(include=[np.number])
        numeric = numeric.loc[:, numeric.nunique() > 1]  # drop constants

        # Select top MAX_FEATURES by fill-rate then variance
        fill_rate = numeric.notna().mean()
        numeric   = numeric[fill_rate[fill_rate > 0.5].index]  # ≥50% non-null
        if len(numeric.columns) > MAX_FEATURES:
            variance = numeric.var().sort_values(ascending=False)
            numeric  = numeric[variance.head(MAX_FEATURES).index.tolist()]

        feature_cols = [c for c in numeric.columns if c not in ('target','_fwd_ret')]
        data = numeric[feature_cols].copy()
        data = data.fillna(data.median())

        y_full = df['target'].values

        # Scale
        scaler = StandardScaler()
        X_flat = scaler.fit_transform(data.values)

        # Build sequences
        X_seq, y_seq = [], []
        for i in range(SEQ_LEN, len(X_flat)):
            X_seq.append(X_flat[i - SEQ_LEN: i])
            y_seq.append(y_full[i])

        X_seq = np.array(X_seq, dtype=np.float32)
        y_seq = np.array(y_seq, dtype=np.int64)

        return X_seq, y_seq, feature_cols, scaler

    # ── Model definition ──────────────────────────────────────────────────────

    def _build_model(self, n_features: int):
        """Build and return the LSTM nn.Module."""
        import torch
        import torch.nn as nn

        class TradingLSTM(nn.Module):
            def __init__(self, n_feat, hidden1, hidden2, fc_size, drop1, drop2):
                super().__init__()
                self.lstm1   = nn.LSTM(n_feat, hidden1, batch_first=True, bidirectional=True)
                self.drop1   = nn.Dropout(drop1)
                self.lstm2   = nn.LSTM(hidden1 * 2, hidden2, batch_first=True)
                self.drop2   = nn.Dropout(drop2)
                self.fc1     = nn.Linear(hidden2, fc_size)
                self.relu    = nn.ReLU()
                self.fc2     = nn.Linear(fc_size, 2)

            def forward(self, x):
                out, _  = self.lstm1(x)
                out     = self.drop1(out)
                out, _  = self.lstm2(out)
                out     = self.drop2(out[:, -1, :])   # last timestep
                out     = self.relu(self.fc1(out))
                return self.fc2(out)

        return TradingLSTM(n_features, HIDDEN_SIZE, HIDDEN_SIZE2, FC_SIZE, DROPOUT, DROPOUT2)

    # ── Training ──────────────────────────────────────────────────────────────

    def train(self, df: pd.DataFrame) -> dict:
        """
        Train the LSTM on a DataFrame loaded from master_trading_feature_table.
        Returns metrics dict compatible with MultiModelTrainer.
        Saves model to models/saved/lstm_model.pt
        """
        if not self._available:
            return {}

        import torch
        import torch.nn as nn
        from torch.utils.data import DataLoader, TensorDataset
        from sklearn.metrics import accuracy_score, precision_score, recall_score, f1_score
        from torch.cuda.amp import GradScaler, autocast

        logger.info('LSTMTrainer: preparing sequences…')
        X, y, feat_cols, sk_scaler = self.prepare_sequences(df)

        n_samples = len(X)
        split     = int(n_samples * 0.80)
        X_tr, X_te = X[:split], X[split:]
        y_tr, y_te = y[:split], y[split:]
        logger.info(f'LSTM  sequences: train={len(X_tr)}  test={len(X_te)}  features={X.shape[2]}')

        # Class weights for imbalance
        n_pos = int(y_tr.sum())
        n_neg = len(y_tr) - n_pos
        pos_w = n_neg / max(n_pos, 1)
        weights = torch.tensor([1.0, pos_w], dtype=torch.float32).to(self.device)

        model = self._build_model(X.shape[2]).to(self.device)
        criterion = nn.CrossEntropyLoss(weight=weights)
        optimizer = torch.optim.AdamW(model.parameters(), lr=LR, weight_decay=1e-4)
        scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=EPOCHS)
        amp_scaler = GradScaler() if self.device.type == 'cuda' else None

        # DataLoaders
        X_tr_t = torch.tensor(X_tr).to(self.device)
        y_tr_t = torch.tensor(y_tr).to(self.device)
        X_te_t = torch.tensor(X_te).to(self.device)
        y_te_t = torch.tensor(y_te).to(self.device)

        train_ds = TensorDataset(X_tr_t, y_tr_t)
        train_dl = DataLoader(train_ds, batch_size=BATCH_SIZE, shuffle=True, drop_last=True)

        # Training loop with early stopping
        best_val_loss = float('inf')
        patience_cnt  = 0
        best_state    = None

        for epoch in range(1, EPOCHS + 1):
            model.train()
            ep_loss = 0.0
            for xb, yb in train_dl:
                optimizer.zero_grad()
                if amp_scaler:
                    with autocast():
                        logits = model(xb)
                        loss   = criterion(logits, yb)
                    amp_scaler.scale(loss).backward()
                    amp_scaler.unscale_(optimizer)
                    nn.utils.clip_grad_norm_(model.parameters(), 1.0)
                    amp_scaler.step(optimizer)
                    amp_scaler.update()
                else:
                    logits = model(xb)
                    loss   = criterion(logits, yb)
                    loss.backward()
                    nn.utils.clip_grad_norm_(model.parameters(), 1.0)
                    optimizer.step()
                ep_loss += loss.item()

            scheduler.step()

            # Validation
            model.eval()
            with torch.no_grad():
                val_logits = model(X_te_t)
                val_loss   = criterion(val_logits, y_te_t).item()
                val_preds  = val_logits.argmax(dim=1).cpu().numpy()

            val_acc = accuracy_score(y_te, val_preds)
            if epoch % 10 == 0 or epoch <= 3:
                logger.info(f'  LSTM epoch {epoch:3d}/{EPOCHS}  '
                            f'train_loss={ep_loss/len(train_dl):.4f}  '
                            f'val_loss={val_loss:.4f}  val_acc={val_acc:.4f}')

            if val_loss < best_val_loss - 1e-4:
                best_val_loss = val_loss
                patience_cnt  = 0
                best_state    = {k: v.clone() for k, v in model.state_dict().items()}
            else:
                patience_cnt += 1
                if patience_cnt >= EARLY_STOP:
                    logger.info(f'  Early stopping at epoch {epoch}')
                    break

        # Restore best weights
        if best_state:
            model.load_state_dict(best_state)

        # Final evaluation
        model.eval()
        with torch.no_grad():
            tr_preds = model(X_tr_t).argmax(dim=1).cpu().numpy()
            te_preds = model(X_te_t).argmax(dim=1).cpu().numpy()

        metrics = {
            'train_accuracy': round(float(accuracy_score(y_tr, tr_preds)), 4),
            'test_accuracy':  round(float(accuracy_score(y_te, te_preds)), 4),
            'precision':      round(float(precision_score(y_te, te_preds, zero_division=0)), 4),
            'recall':         round(float(recall_score(y_te,    te_preds, zero_division=0)), 4),
            'f1':             round(float(f1_score(y_te,         te_preds, zero_division=0)), 4),
        }
        logger.info(
            f'LSTM  acc={metrics["test_accuracy"]:.4f}  '
            f'prec={metrics["precision"]:.4f}  rec={metrics["recall"]:.4f}  f1={metrics["f1"]:.4f}'
        )

        # Save
        os.makedirs(_SAVED_DIR, exist_ok=True)
        state_path = os.path.join(_SAVED_DIR, 'lstm_model.pt')
        torch.save({
            'model_state': best_state or model.state_dict(),
            'n_features':  X.shape[2],
            'seq_len':     SEQ_LEN,
            'hidden1':     HIDDEN_SIZE,
            'hidden2':     HIDDEN_SIZE2,
            'fc_size':     FC_SIZE,
        }, state_path)
        logger.info(f'  LSTM state saved → {state_path}')

        # Also save in jolib dict format (standard for signal_engine)
        pkl_path = os.path.join(_SAVED_DIR, 'lstm_model.pkl')
        joblib.dump({
            'model':           model.cpu(),        # CPU for inference
            'scaler':          sk_scaler,
            'feature_columns': feat_cols,
            'metrics':         metrics,
            'seq_len':         SEQ_LEN,
            'model_type':      'LSTM',
            'trained_at':      datetime.now().isoformat(),
        }, pkl_path)
        logger.info(f'  LSTM pkl saved → {pkl_path}')

        return metrics

    def predict(self, window_df: pd.DataFrame, model_payload: dict) -> dict:
        """
        Make a prediction from a sliding window DataFrame.
        model_payload: loaded from lstm_model.pkl (dict with 'model','scaler','feature_columns','seq_len')

        Returns {'direction': 'BUY'|'HOLD', 'confidence': float, 'probabilities': [p0, p1]}
        """
        if not self._available:
            return {}

        import torch
        import torch.nn.functional as F

        model       = model_payload['model']
        scaler      = model_payload['scaler']
        feat_cols   = model_payload['feature_columns']
        seq_len     = model_payload.get('seq_len', SEQ_LEN)
        model.eval()

        # Select & scale features
        available = [c for c in feat_cols if c in window_df.columns]
        data = window_df[available].fillna(window_df[available].median()).copy()

        if len(data) < seq_len:
            return {'direction': 'HOLD', 'confidence': 0.0}

        seq  = data.tail(seq_len).values.astype(np.float32)
        seq  = scaler.transform(seq)
        x_t  = torch.tensor(seq[np.newaxis, :, :])   # (1, seq_len, features)

        with torch.no_grad():
            logits = model(x_t)
            probs  = F.softmax(logits, dim=1).squeeze().numpy()

        direction  = 'BUY' if probs[1] > 0.55 else 'HOLD'
        confidence = round(float(probs[1]), 4)
        return {'direction': direction, 'confidence': confidence,
                'probabilities': probs.tolist()}


# ── Standalone runner ──────────────────────────────────────────────────────────

if __name__ == '__main__':
    from utils.database import db
    logger.info('Loading training data for LSTM…')
    df = db.read_sql(
        "SELECT * FROM master_trading_feature_table ORDER BY candle_time"
    )
    if df.empty:
        logger.error('No data in master_trading_feature_table')
    else:
        trainer = LSTMTradingClassifier()
        metrics = trainer.train(df)
        logger.info(f'LSTM training complete: {metrics}')
