// Charts JavaScript - Live chart rendering
let niftyChart = null;
let bankniftyChart = null;

$(document).ready(function() {
    initializeCharts();
    loadChartData();
    
    // Refresh every 30 seconds
    setInterval(loadChartData, 30000);
});

function initializeCharts() {
    // Initialize Nifty chart
    const niftyCtx = document.getElementById('niftyLiveChart');
    if (niftyCtx) {
        niftyChart = new Chart(niftyCtx, {
            type: 'line',
            data: {
                labels: [],
                datasets: [{
                    label: 'Nifty 50',
                    data: [],
                    borderColor: 'rgb(76, 110, 245)',
                    backgroundColor: 'rgba(76, 110, 245, 0.1)',
                    tension: 0.4
                }]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: {
                    legend: {
                        display: true,
                        position: 'top'
                    }
                },
                scales: {
                    y: {
                        beginAtZero: false
                    }
                }
            }
        });
    }
    
    // Initialize Bank Nifty chart
    const bankniftyCtx = document.getElementById('bankniftyLiveChart');
    if (bankniftyCtx) {
        bankniftyChart = new Chart(bankniftyCtx, {
            type: 'line',
            data: {
                labels: [],
                datasets: [{
                    label: 'Bank Nifty',
                    data: [],
                    borderColor: 'rgb(255, 107, 107)',
                    backgroundColor: 'rgba(255, 107, 107, 0.1)',
                    tension: 0.4
                }]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: {
                    legend: {
                        display: true,
                        position: 'top'
                    }
                },
                scales: {
                    y: {
                        beginAtZero: false
                    }
                }
            }
        });
    }
}

async function loadChartData() {
    try {
        const response = await fetch('/api/chart-data/NIFTY/3min');
        const data = await response.json();
        
        if (data.status === 'success' && data.candles) {
            updateChart(niftyChart, data.candles);
        }
    } catch (error) {
        console.error('Error loading chart data:', error);
    }
}

function updateChart(chart, candles) {
    if (!chart || !candles || candles.length === 0) return;
    
    const labels = candles.map(c => new Date(c.candle_time).toLocaleTimeString());
    const data = candles.map(c => c.close_price);
    
    chart.data.labels = labels;
    chart.data.datasets[0].data = data;
    chart.update();
}
