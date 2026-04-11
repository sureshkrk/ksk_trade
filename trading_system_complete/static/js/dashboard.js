// Dashboard JavaScript
console.log('Dashboard loaded');

// Load stats on page load
window.addEventListener('DOMContentLoaded', function() {
    loadStats();
    loadRecentTrades();
    loadOpenPositions();
    loadCorporateEvents();
    
    // Refresh every 10 seconds
    setInterval(loadStats, 10000);
});

async function loadCorporateEvents() {
    try {
        const response = await fetch('/api/corporate-events');
        const data = await response.json();
        
        const tbody = document.querySelector('#corporate-events-table tbody');
        if (data.status === 'success' && data.events && data.events.length > 0) {
            tbody.innerHTML = data.events.slice(0, 10).map(event => `
                <tr>
                    <td>${new Date(event.event_date).toLocaleDateString('en-IN')} </td>
                    <td><strong>${event.symbol} </strong></td>
                    <td><span class="badge bg-info">${event.event_type} </span></td>
                    <td>${event.description || '-'} </td>
                    <td>${event.dividend_amount ? '₹' + event.dividend_amount : '-'} </td>
                </tr>
            `).join('');
        } else {
            tbody.innerHTML = '<tr><td colspan="5" class="text-center">No upcoming events</td></tr>';
        }
    } catch (error) {
        console.error('Error loading corporate events:', error);
        document.querySelector('#corporate-events-table tbody').innerHTML = '<tr><td colspan="5" class="text-center text-danger">Error loading data</td></tr>';
    }
}

async function loadStats() {
    try {
        const response = await fetch('/api/stats');
        const data = await response.json();
        
        if (data.status === 'success') {
            document.getElementById('total-trades').textContent = data.total_trades;
            document.getElementById('total-pnl').textContent = '₹' + data.total_pnl.toFixed(2);
            document.getElementById('win-rate').textContent = data.win_rate.toFixed(1) + '%';
            document.getElementById('open-positions').textContent = data.open_positions;
        }
    } catch (error) {
        console.error('Error loading stats:', error);
    }
}

async function loadRecentTrades() {
    try {
        const response = await fetch('/api/recent-trades');
        const data = await response.json();
        
        if (data.status === 'success' && data.trades) {
            const tbody = document.querySelector('#recent-trades-table tbody');
            tbody.innerHTML = data.trades.map(trade => `
                <tr>
                    <td>${new Date(trade.trade_time).toLocaleTimeString()}</td>
                    <td>${trade.trade_direction}</td>
                    <td>${trade.strike_price}</td>
                    <td class="${trade.pnl_points > 0 ? 'text-success' : 'text-danger'}">
                        ${trade.pnl_points ? trade.pnl_points.toFixed(2) : '-'}
                    </td>
                    <td><span class="badge bg-${trade.trade_status === 'OPEN' ? 'warning' : 'success'}">${trade.trade_status}</span></td>
                </tr>
            `).join('');
        }
    } catch (error) {
        console.error('Error loading trades:', error);
    }
}

async function loadOpenPositions() {
    try {
        const response = await fetch('/api/open-positions');
        const data = await response.json();
        
        if (data.status === 'success' && data.positions) {
            const tbody = document.querySelector('#open-positions-table tbody');
            if (data.positions.length === 0) {
                tbody.innerHTML = '<tr><td colspan="5" class="text-center">No open positions</td></tr>';
            } else {
                tbody.innerHTML = data.positions.map(pos => `
                    <tr>
                        <td>${pos.tradingsymbol || pos.strike_price}</td>
                        <td>${pos.entry_price}</td>
                        <td>-</td>
                        <td>-</td>
                        <td><button class="btn btn-sm btn-danger">Close</button></td>
                    </tr>
                `).join('');
            }
        }
    } catch (error) {
        console.error('Error loading positions:', error);
    }
}

async function startPipeline(type) {
    try {
        const response = await fetch(`/api/pipeline/start/${type}`, { method: 'POST' });
        const data = await response.json();
        
        if (data.status === 'success') {
            document.getElementById(`status-${type}`).textContent = 'Running';
            alert(`${type} pipeline started successfully!`);
        }
    } catch (error) {
        console.error('Error starting pipeline:', error);
    }
}

async function stopPipeline(type) {
    try {
        const response = await fetch(`/api/pipeline/stop/${type}`, { method: 'POST' });
        const data = await response.json();
        
        if (data.status === 'success') {
            document.getElementById(`status-${type}`).textContent = 'Stopped';
            alert(`${type} pipeline stopped successfully!`);
        }
    } catch (error) {
        console.error('Error stopping pipeline:', error);
    }
}

// WebSocket update handler
window.updateDashboard = function(data) {
    if (data.stats) {
        // Update stats from WebSocket
        const stats = data.stats;
        if (stats.total_trades !== undefined) {
            document.getElementById('total-trades').textContent = stats.total_trades;
        }
    }

    // Route training events to the dashboard.html handler (defined in extra_js block)
    const trainingTypes = ['training_progress', 'training_complete', 'training_error'];
    if (trainingTypes.includes(data.type) && typeof window.handleTrainingProgress === 'function') {
        window.handleTrainingProgress(data);
    }
};