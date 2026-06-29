import dash
from dash import dcc, html
from dash.dependencies import Input, Output
import yfinance as yf
import pandas as pd
import numpy as np
import plotly.graph_objects as go
from plotly.subplots import make_subplots

app = dash.Dash(__name__)
server = app.server

def calculate_market_engine(ticker_symbol="SPY"):
    try:
        ticker = yf.Ticker(ticker_symbol)
        df = ticker.history(period="1d", interval="5m")
        if df.empty or len(df) < 20:
            return pd.DataFrame(), pd.DataFrame(), 0.0, 0.0, 0.0, "Neutral"
            
        # TIMEZONE CONVERSION FIX: 
        # 1. Ensure it knows the data incoming is New York time (EST)
        # 2. Convert those timestamps explicitly to Pacific Time (PST)
        # 3. Strip the zone tag so Plotly renders custom background shapes flawlessly
        if df.index.tz is None:
            df.index = df.index.tz_localize('America/New_York')
        df.index = df.index.tz_convert('America/Los_Angeles').tz_localize(None)
            
        current_price = df['Close'].iloc[-1]
        
        # 1. ADVANCED VOLUME & VOLATILITY FILTERS (CHOP AVOIDANCE)
        df['Vol_MA'] = df['Volume'].rolling(window=20).mean()
        
        df['MA20'] = df['Close'].rolling(window=20).mean()
        df['Std20'] = df['Close'].rolling(window=20).std()
        df['BB_Upper'] = df['MA20'] + (2 * df['Std20'])
        df['BB_Lower'] = df['MA20'] - (2 * df['Std20'])
        df['BB_Width'] = (df['BB_Upper'] - df['BB_Lower']) / df['MA20']
        df['BB_Width_MA'] = df['BB_Width'].rolling(window=20).mean()
        
        df['Entry_Signal'] = "GO ZONE"
        df.loc[(df['Volume'] < df['Vol_MA'] * 0.85) | (df['BB_Width'] < df['BB_Width_MA'] * 0.9), 'Entry_Signal'] = "NO-GO ZONE"

        # 2. GEX / OPEN INTEREST ENGINE
        expirations = ticker.options
        if not expirations:
            return df, pd.DataFrame(), current_price, 0.0, 0.0, "Neutral"
            
        opt_chain = ticker.option_chain(expirations[0])
        calls = pd.DataFrame(opt_chain.calls)
        puts = pd.DataFrame(opt_chain.puts)
        
        if calls.empty or puts.empty:
            return df, pd.DataFrame(), current_price, 0.0, 0.0, "Neutral"
            
        calls['NetOI'] = calls['openInterest'].fillna(0)
        puts['NetOI'] = puts['openInterest'].fillna(0) * -1
        
        # ETFs get an ultra-focused 1.2% trading band; active equities get a flexible 2.5% band
        is_index = ticker_symbol in ["SPY", "IWM"]
        band_pct = 0.012 if is_index else 0.025
        
        price_floor, price_ceiling = current_price * (1.0 - band_pct), current_price * (1.0 + band_pct)
        calls = calls[(calls['strike'] >= price_floor) & (calls['strike'] <= price_ceiling)].copy()
        puts = puts[(puts['strike'] >= price_floor) & (puts['strike'] <= price_ceiling)].copy()
        
        call_wall_strike = calls.loc[calls['NetOI'].idxmax()]['strike'] if not calls.empty else 0.0
        put_wall_strike = puts.loc[puts['NetOI'].idxmin()]['strike'] if not puts.empty else 0.0
        
        total_call_oi = calls['NetOI'].sum()
        total_put_oi = abs(puts['NetOI'].sum())
        
        if total_call_oi > total_put_oi * 1.15:
            market_bias = "BULLISH MAGNET REGIME"
        elif total_put_oi > total_call_oi * 1.15:
            market_bias = "BEARISH REGIME"
        else:
            market_bias = "CHOP CONSOLIDATION EXPECTED"
            
        gex_df = pd.concat([calls[['strike', 'NetOI']], puts[['strike', 'NetOI']]]).groupby('strike').sum().reset_index()
        
        # Boost noise-reduction filter to 42%
        max_oi = gex_df['NetOI'].abs().max()
        if max_oi > 0:
            gex_df = gex_df[gex_df['NetOI'].abs() > (max_oi * 0.42)]
            
        return df, gex_df, current_price, call_wall_strike, put_wall_strike, market_bias
    except Exception as e:
        print(f"Engine Error: {e}")
        return pd.DataFrame(), pd.DataFrame(), 0.0, 0.0, 0.0, "Neutral"

# Interface UI
app.layout = html.Div(style={'backgroundColor': '#0b0e14', 'color': '#FFFFFF', 'fontFamily': 'sans-serif', 'padding': '10px'}, children=[
    
    html.Div(style={'display': 'flex', 'justifyContent': 'space-between', 'alignItems': 'center', 'margin': '10px 20px'}, children=[
        html.Div([
            html.H2(id="chart-title", style={'letterSpacing': '2px', 'fontSize': '20px', 'color': '#eceff1', 'margin': '0'}),
            html.Div(id="bias-indicator", style={'fontSize': '13px', 'marginTop': '4px', 'fontWeight': 'bold'})
        ]),
        
        html.Div(style={'display': 'flex', 'gap': '30px', 'backgroundColor': '#161a25', 'padding': '10px 20px', 'borderRadius': '6px', 'border': '1px solid #1e222d'}, children=[
            html.Div([html.Div("CALL WALL", style={'fontSize': '10px', 'color': '#90a4ae'}), html.Div(id="hud-call-wall", style={'fontSize': '18px', 'color': '#00b0ff', 'fontWeight': 'bold'})]),
            html.Div([html.Div("SPOT PRICE", style={'fontSize': '10px', 'color': '#90a4ae'}), html.Div(id="hud-spot-price", style={'fontSize': '18px', 'color': '#ffffff', 'fontWeight': 'bold'})]),
            html.Div([html.Div("PUT WALL", style={'fontSize': '10px', 'color': '#90a4ae'}), html.Div(id="hud-put-wall", style={'fontSize': '18px', 'color': '#ff3d00', 'fontWeight': 'bold'})]),
        ]),
        
        html.Div(style={'width': '200px'}, children=[
            dcc.Dropdown(
                id='ticker-dropdown',
                options=[{'label': 'SPY', 'value': 'SPY'}, {'label': 'IWM', 'value': 'IWM'}, {'label': 'NVDA', 'value': 'NVDA'}, {'label': 'TSLA', 'value': 'TSLA'}, {'label': 'AAPL', 'value': 'AAPL'}],
                value='SPY', clearable=False, searchable=True, style={'backgroundColor': '#ffffff', 'color': '#000000'}
            )
        ])
    ]),
    
    dcc.Graph(id='gex-heatmap-chart', style={'height': '86vh'}),
    dcc.Interval(id='interval-component', interval=30*1000, n_intervals=0)
])

@app.callback(
    [Output('gex-heatmap-chart', 'figure'), Output('chart-title', 'children'), Output('bias-indicator', 'children'),
     Output('bias-indicator', 'style'), Output('hud-call-wall', 'children'), Output('hud-spot-price', 'children'), Output('hud-put-wall', 'children')],
    [Input('interval-component', 'n_intervals'), Input('ticker-dropdown', 'value')])
def update_chart(n, selected_ticker):
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.03, row_heights=[0.8, 0.2])
    title_text = f"{selected_ticker} CONTEXT ENGINE"
    
    try:
        price_df, gex_df, spot_price, call_wall, put_wall, market_bias = calculate_market_engine(selected_ticker)
        if price_df.empty:
            return fig, title_text, "Syncing...", {}, "N/A", "N/A", "N/A"
            
        bias_color = '#00b0ff' if "BULLISH" in market_bias else ('#ff3d00' if "BEARISH" in market_bias else '#ffb300')
        bias_style = {'fontSize': '13px', 'marginTop': '4px', 'fontWeight': 'bold', 'color': bias_color}
        
        # 1. Main Candlestick Chart (Row 1)
        fig.add_trace(go.Candlestick(
            x=price_df.index, open=price_df['Open'], high=price_df['High'], low=price_df['Low'], close=price_df['Close'],
            name="Price", increasing_line_color='#00b0ff', decreasing_line_color='#ff3d00',
            increasing_fillcolor='rgba(0,176,255,0.2)', decreasing_fillcolor='rgba(255,61,0,0.2)'
        ), row=1, col=1)
        
        # 2. Dynamic Smart Volume Bars (Row 2)
        v_colors = ['#00e676' if (v > ma) else '#37474f' for v, ma in zip(price_df['Volume'], price_df['Vol_MA'])]
        fig.add_trace(go.Bar(
            x=price_df.index, y=price_df['Volume'], name="Volume", marker_color=v_colors, opacity=0.8
        ), row=2, col=1)
        
        fig.add_trace(go.Scatter(
            x=price_df.index, y=price_df['Vol_MA'], name="Vol Avg", line=dict(color='#90a4ae', width=1.5, dash='dash')
        ), row=2, col=1)

        # 3. CHOP ZONE BACKDROP FILLER
        for i in range(1, len(price_df)):
            if price_df['Entry_Signal'].iloc[i] == "NO-GO ZONE":
                fig.add_vrect(
                    x0=price_df.index[i-1], x1=price_df.index[i],
                    fillcolor="rgba(33, 33, 33, 0.45)", line_width=0, layer="below", row=1, col=1
                )

        # 4. Render Horizontal GEX Walls (Right Axis)
        last_time = price_df.index[-1]
        extended_time = last_time + pd.Timedelta(minutes=30)
        start_block_time = last_time + pd.Timedelta(minutes=1)

        if not gex_df.empty:
            max_oi = gex_df['NetOI'].abs().max()
            for _, row in gex_df.iterrows():
                strike = row['strike']
                oi_val = row['NetOI']
                base_color = "rgba(0, 176, 255, " if oi_val > 0 else "rgba(255, 61, 0, "
                intensity = (abs(oi_val) / max_oi) if max_oi > 0 else 1
                
                if strike == call_wall or strike == put_wall:
                    opacity = 0.80
                    box_thickness = 0.0006
                else:
                    opacity = min(intensity * 0.35, 0.25)
                    box_thickness = 0.00025
                
                fig.add_shape(
                    type="rect", x0=start_block_time, x1=extended_time,
                    y0=strike - (spot_price * box_thickness), y1=strike + (spot_price * box_thickness),
                    fillcolor=f"{base_color}{opacity})", line_width=0, layer="below", row=1, col=1
                )
                
        fig.update_layout(
            template="plotly_dark", xaxis_rangeslider_visible=False,
            yaxis=dict(side="right", gridcolor="#161920", zeroline=False),
            yaxis2=dict(side="right", showgrid=False, title="Vol"),
            xaxis=dict(gridcolor="#161920"), margin=dict(l=40, r=80, t=10, b=30),
            plot_bgcolor="#0b0e14", paper_bgcolor="#0b0e14", showlegend=False
        )
        return fig, title_text, f"MARKET POSTURE: {market_bias}", bias_style, f"${call_wall:,.2f}", f"${spot_price:,.2f}", f"${put_wall:,.2f}"
    except Exception as e:
        print(f"Render Error: {e}")
        return fig, title_text, "Error", {}, "N/A", "N/A", "N/A"

if __name__ == '__main__':
    app.run(debug=True)
