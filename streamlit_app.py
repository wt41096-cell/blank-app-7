import streamlit as st
from streamlit_autorefresh import st_autorefresh
import yfinance as yf
import requests
import pandas as pd
import numpy as np
import plotly.graph_objects as go
from datetime import datetime, timedelta, timezone

st.set_page_config(
    page_title="Institutional Trading Terminal",
    layout="wide",
    initial_sidebar_state="collapsed",
)

st_autorefresh(interval=10_000, key="terminal_refresh")

ASSET_CONFIG = {
    "GOLD": {
        "display": "Gold",
        "primary_ticker": "GC=F",
        "fallback_ticker": "XAUUSD=X",
        "type": "commodity",
        "binance_symbol": None,
        "coingecko_id": None,
    },
    "BTC": {
        "display": "Bitcoin",
        "primary_ticker": "BTC-USD",
        "fallback_ticker": None,
        "type": "crypto",
        "binance_symbol": "BTCUSDT",
        "coingecko_id": "bitcoin",
    },
    "ETH": {
        "display": "Ethereum",
        "primary_ticker": "ETH-USD",
        "fallback_ticker": None,
        "type": "crypto",
        "binance_symbol": "ETHUSDT",
        "coingecko_id": "ethereum",
    },
}

DXY_TICKER = "DX-Y.NYB"

CACHE_KEY = "terminal_asset_cache"

STYLE = """
<style>
body {
    background-color: #020617;
    color: #e5e7eb;
}
section[data-testid='stSidebar'] {
    background: #060b15;
}
.stApp {
    background: linear-gradient(180deg, #020617 0%, #07101c 100%);
}
.metric-container .metric-text {
    color: #e5e7eb;
}
.asset-card {
    border: 1px solid rgba(209, 213, 219, 0.08);
    border-radius: 18px;
    padding: 22px;
    background: rgba(15, 23, 42, 0.88);
}
.asset-title {
    font-size: 24px;
    font-weight: 700;
    margin-bottom: 8px;
}
.asset-hint {
    color: #94a3b8;
    margin-bottom: 14px;
}
.status-pill {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    border-radius: 999px;
    padding: 10px 16px;
    color: #fff;
    font-weight: 700;
    letter-spacing: 0.02em;
}
.status-buy { background: #0f766e; }
.status-sell { background: #b91c1c; }
.status-wait { background: #475569; }
.status-paused { background: #334155; }
.status-no-trade { background: #334155; }
.card-label { color: #94a3b8; font-size: 13px; margin: 0; }
.card-value { font-size: 18px; font-weight: 700; margin: 4px 0 12px; }
.signal-badge { font-size: 22px; font-weight: 800; }
iframediv { margin-top: 8px; }
</style>
"""

st.markdown(STYLE, unsafe_allow_html=True)

if CACHE_KEY not in st.session_state:
    st.session_state[CACHE_KEY] = {}


def safe_request(url, params=None, headers=None, timeout=8, retries=3):
    for attempt in range(retries):
        try:
            response = requests.get(url, params=params, headers=headers, timeout=timeout)
            if response.status_code == 200:
                return response.json()
        except Exception:
            continue
    return None


def fetch_yahoo_history(ticker, period="21d", interval="15m"):
    try:
        data = yf.download(tickers=ticker, period=period, interval=interval, progress=False, threads=False)
        if data is None or data.empty:
            return pd.DataFrame()
        if hasattr(data.columns, "nlevels") and data.columns.nlevels > 1:
            flattened = [col[0] if col[0] else col[1] for col in data.columns]
            data.columns = flattened
        data = data.dropna(how="all")
        return data
    except Exception:
        return pd.DataFrame()


def fetch_binance_ticker(symbol):
    if not symbol:
        return None
    return safe_request("https://api.binance.com/api/v3/ticker/24hr", params={"symbol": symbol})


def fetch_binance_depth(symbol):
    if not symbol:
        return None
    return safe_request("https://api.binance.com/api/v3/depth", params={"symbol": symbol, "limit": 100})


def fetch_coingecko_market(asset_id):
    if not asset_id:
        return None
    url = "https://api.coingecko.com/api/v3/coins/markets"
    params = {
        "vs_currency": "usd",
        "ids": asset_id,
        "price_change_percentage": "24h,7d",
    }
    data = safe_request(url, params=params)
    return data[0] if isinstance(data, list) and data else None


def fetch_dxy():
    return fetch_yahoo_history(DXY_TICKER, period="45d", interval="60m")


def compute_atr(history):
    if history.empty or len(history) < 5:
        return None
    high = history["High"]
    low = history["Low"]
    close = history["Close"]
    prev_close = close.shift(1)
    tr = pd.concat([
        high - low,
        (high - prev_close).abs(),
        (low - prev_close).abs(),
    ], axis=1).max(axis=1)
    atr = tr.rolling(14, min_periods=1).mean().iloc[-1]
    return float(atr) if not np.isnan(atr) else None


def compute_trend_levels(history):
    close = history["Close"]
    levels = {}
    levels["ma20"] = float(close.rolling(20, min_periods=1).mean().iloc[-1])
    levels["ma50"] = float(close.rolling(50, min_periods=1).mean().iloc[-1])
    levels["ma100"] = float(close.rolling(100, min_periods=1).mean().iloc[-1])
    levels["momentum"] = float((close.iloc[-1] - close.iloc[-10]) / close.iloc[-10] * 100) if len(close) > 10 else 0.0
    return levels


def compute_session_status():
    utc_now = datetime.now(timezone.utc)
    hour = utc_now.hour
    london = 8 <= hour < 16
    newyork = 13 <= hour < 21
    if london and newyork:
        return "NY / London active"
    if newyork:
        return "New York session"
    if london:
        return "London session"
    return "Quiet session"


def score_market(asset, payload):
    score = 0
    score += 18 if payload["structure_favor"] else 0
    score += 16 if payload["mtfa_bull"] else 0
    score += 14 if payload["volume_support"] else 0
    score += 12 if payload["whale_support"] else 0
    score += 10 if payload["macro_safe"] else 0
    score += 10 if payload["dxy_support"] else 0
    score += 10 if payload["session_active"] else 0
    score += 10 if payload["trend_strength"] else 0
    return min(max(int(score), 0), 100)


def compute_whale_status(depth_data, volume_alert):
    if depth_data is None or not isinstance(depth_data, dict):
        return "Data unavailable"
    bids = depth_data.get("bids", [])
    asks = depth_data.get("asks", [])
    buy_sum = sum(float(price) * float(qty) for price, qty in bids[:20])
    sell_sum = sum(float(price) * float(qty) for price, qty in asks[:20])
    ratio = buy_sum / max(sell_sum, 1)
    if ratio > 1.2 and volume_alert:
        return "Whale accumulation"
    if ratio < 0.85 and volume_alert:
        return "Whale distribution"
    if ratio > 1.05:
        return "Bid-side pressure"
    if ratio < 0.95:
        return "Ask-side pressure"
    return "Balanced liquidity"


def build_asset_signal(key, config, dxy_data, global_sentiment):
    asset_cache = st.session_state[CACHE_KEY].get(key, {})
    result = {
        "name": config["display"],
        "signal": "PAUSED",
        "price": None,
        "trend": "Neutral",
        "entry": None,
        "stop_loss": None,
        "take_profit": None,
        "risk_reward": None,
        "confidence": 0,
        "score": 0,
        "market_strength": "Unknown",
        "whale_status": "Unavailable",
        "session_status": compute_session_status(),
        "macro_status": "Checking",
        "last_update": asset_cache.get("last_update"),
        "active_source": asset_cache.get("active_source", "Pending"),
        "reasons": "Awaiting data",
    }

    if st.session_state.get("risk_lock"):
        result["signal"] = "RISK LOCK"
        result["macro_status"] = "Risk lock active"

    market_history = pd.DataFrame()
    price = None
    source_label = None
    latest_update = None
    binance_data = None
    depth_data = None
    cg_data = None

    try:
        if config["type"] == "commodity":
            primary_history = fetch_yahoo_history(config["primary_ticker"], period="14d", interval="15m")
            if not primary_history.empty:
                market_history = primary_history
                price = float(primary_history["Close"].iloc[-1])
                source_label = config["primary_ticker"]
            else:
                fallback_history = fetch_yahoo_history(config["fallback_ticker"], period="14d", interval="15m")
                if not fallback_history.empty:
                    market_history = fallback_history
                    price = float(fallback_history["Close"].iloc[-1])
                    source_label = config["fallback_ticker"]
        else:
            binance_data = fetch_binance_ticker(config["binance_symbol"])
            if binance_data and binance_data.get("lastPrice"):
                price = float(binance_data["lastPrice"])
                source_label = "Binance"
            cg_data = fetch_coingecko_market(config["coingecko_id"])
            if market_history.empty:
                market_history = fetch_yahoo_history(config["primary_ticker"], period="21d", interval="15m")
            if market_history.empty and cg_data and cg_data.get("last_updated"):
                market_history = fetch_yahoo_history(config["primary_ticker"], period="7d", interval="30m")

        if price is None and not market_history.empty:
            price = float(market_history["Close"].iloc[-1])
            source_label = source_label or "Yahoo Finance"

        if market_history.empty and price is None:
            raise ValueError("No data")

        latest_update = datetime.now(timezone.utc)

        atr = compute_atr(market_history)
        levels = compute_trend_levels(market_history)
        volume = float(market_history["Volume"].iloc[-1]) if "Volume" in market_history.columns and not market_history.empty else 0.0
        avg_volume = float(market_history["Volume"].rolling(20, min_periods=1).mean().iloc[-1]) if "Volume" in market_history.columns else 0.0
        volume_alert = volume > avg_volume * 1.25 if avg_volume > 0 else False
        trend_score = price > levels["ma50"] if levels["ma50"] else False
        trend_strength = abs(levels["momentum"] or 0) > 0.25

        price_15m = market_history["Close"].iloc[-1]
        price_1h = market_history["Close"].resample("1h").last().dropna()
        price_4h = market_history["Close"].resample("4h").last().dropna()
        mtfa_bull = False
        if len(price_4h) > 4 and len(price_1h) > 4:
            mtfa_bull = (price_15m > price_15m * 0.995 and price_1h.iloc[-1] > price_1h.iloc[-4] and price_4h.iloc[-1] > price_4h.iloc[-4])

        dxy_support = True
        if dxy_data is not None and not dxy_data.empty:
            dxy_close = dxy_data["Close"].iloc[-1]
            dxy_recent = dxy_data["Close"].iloc[-8:]
            dxy_support = dxy_close <= dxy_recent.mean()

        macro_safe = True
        if global_sentiment is not None:
            sentiment_score = global_sentiment.get("market_cap_change_percentage_24h_usd", 0.0)
            macro_safe = sentiment_score >= -2.5
            result["macro_status"] = "Macro safe" if macro_safe else "Macro caution"
        else:
            result["macro_status"] = "Macro monitoring"

        depth_data = fetch_binance_depth(config["binance_symbol"]) if config["binance_symbol"] else None
        whale_status = compute_whale_status(depth_data, volume_alert)

        structure_favor = trend_score and volume_alert
        session_active = compute_session_status() != "Quiet session"

        payload = {
            "structure_favor": structure_favor,
            "mtfa_bull": mtfa_bull,
            "volume_support": volume_alert,
            "whale_support": whale_status in ["Whale accumulation", "Bid-side pressure"],
            "macro_safe": macro_safe,
            "dxy_support": dxy_support,
            "session_active": session_active,
            "trend_strength": trend_strength,
        }
        score = score_market(key, payload)

        bias = "bull" if trend_score else "bear"
        if score >= 85 and bias == "bull" and macro_safe:
            signal = "BUY"
        elif score >= 85 and bias == "bear" and macro_safe:
            signal = "SELL"
        elif score >= 70:
            signal = "NO TRADE"
        else:
            signal = "WAIT"

        entry = price * (0.998 if signal == "BUY" else 1.002) if price else None
        stop_loss = price - atr if signal == "BUY" else price + atr if price else None
        take_profit = price + 2 * atr if signal == "BUY" else price - 2 * atr if price else None
        if signal in ["WAIT", "NO TRADE"]:
            entry = price
            stop_loss = price - atr * 0.9 if price else None
            take_profit = price + atr * 1.7 if price else None

        risk_reward = abs((take_profit - entry) / (entry - stop_loss)) if entry and stop_loss and take_profit else None
        trend_label = "Bullish" if bias == "bull" else "Bearish"

        result.update(
            {
                "signal": signal,
                "price": price,
                "trend": trend_label,
                "entry": float(entry) if entry else None,
                "stop_loss": float(stop_loss) if stop_loss else None,
                "take_profit": float(take_profit) if take_profit else None,
                "risk_reward": round(risk_reward, 2) if risk_reward and risk_reward > 0 else None,
                "confidence": score,
                "score": score,
                "market_strength": "Strong" if trend_strength and volume_alert else "Moderate",
                "whale_status": whale_status,
                "session_status": compute_session_status(),
                "last_update": latest_update,
                "active_source": source_label or "Live feed",
                "reasons": ", ".join(
                    [
                        "MTFA aligned" if mtfa_bull else "MTFA mixed",
                        "Volume confirmed" if volume_alert else "Volume stable",
                        whale_status,
                        "DXY supportive" if dxy_support else "DXY caution",
                        result["macro_status"],
                    ]
                ),
            }
        )

        st.session_state[CACHE_KEY][key] = result
    except Exception:
        cached = asset_cache
        if cached:
            cached["signal"] = "PAUSED"
            cached["market_strength"] = cached.get("market_strength", "Paused")
            cached["active_source"] = cached.get("active_source", "Cached")
            cached["reasons"] = "Live feed paused, using last valid state"
            result = cached
        else:
            result["signal"] = "PAUSED"
            result["active_source"] = "Unavailable"
            result["reasons"] = "Market feed unavailable"
        st.session_state[CACHE_KEY][key] = result

    return result


def plot_asset_history(history, asset_data):
    if history.empty or asset_data["price"] is None:
        return None
    trace = go.Scatter(
        x=history.index,
        y=history["Close"],
        mode="lines",
        line={"color": "#7dd3fc", "width": 2},
        name="Price",
        hovertemplate="%{x|%Y-%m-%d %H:%M} <br> $%{y:.2f}<extra></extra>",
    )
    fig = go.Figure(data=[trace])
    if asset_data["entry"]:
        fig.add_hline(y=asset_data["entry"], line=dict(color="#34d399", dash="dash"), annotation_text="Entry", annotation_position="top left")
    if asset_data["stop_loss"]:
        fig.add_hline(y=asset_data["stop_loss"], line=dict(color="#f87171", dash="dash"), annotation_text="Stop", annotation_position="bottom left")
    if asset_data["take_profit"]:
        fig.add_hline(y=asset_data["take_profit"], line=dict(color="#60a5fa", dash="dash"), annotation_text="Target", annotation_position="top right")
    fig.update_layout(
        paper_bgcolor="#0b1220",
        plot_bgcolor="#0b1220",
        font=dict(color="#e2e8f0"),
        margin=dict(t=10, b=10, l=10, r=10),
        xaxis=dict(showgrid=False, showspikes=True, spikecolor="#64748b"),
        yaxis=dict(showgrid=False, showspikes=True, spikecolor="#64748b"),
        height=310,
        showlegend=False,
    )
    return fig


def format_price(value):
    return f"${value:,.2f}" if value is not None else "-"


def render_asset_panel(asset_data, history):
    card_class = f"asset-card"
    status = asset_data["signal"]
    status_class = {
        "BUY": "status-buy",
        "SELL": "status-sell",
        "WAIT": "status-wait",
        "NO TRADE": "status-no-trade",
        "PAUSED": "status-paused",
        "RISK LOCK": "status-paused",
    }.get(status, "status-wait")
    status_label = status

    left, middle, right = st.columns([1, 1.8, 1])
    with left:
        st.markdown(f"<div class=\"asset-card\">", unsafe_allow_html=True)
        st.markdown(f"<div class=\"asset-title\">{asset_data['name']}</div>")
        st.markdown(f"<div class=\"asset-hint\">{asset_data['active_source']} • Updated {asset_data['last_update'].strftime('%H:%M:%S UTC') if asset_data['last_update'] else 'n/a'}</div>")
        st.markdown(f"<div class=\"status-pill {status_class}\">{status_label}</div>")
        st.markdown(f"<p class=\"card-label\">Current price</p><p class=\"card-value\">{format_price(asset_data['price'])}</p>")
        st.markdown(f"<p class=\"card-label\">Trend</p><p class=\"card-value\">{asset_data['trend']}</p>")
        if asset_data["signal"] not in ["PAUSED"]:
            st.markdown(f"<p class=\"card-label\">Entry</p><p class=\"card-value\">{format_price(asset_data['entry'])}</p>")
            st.markdown(f"<p class=\"card-label\">Stop loss</p><p class=\"card-value\">{format_price(asset_data['stop_loss'])}</p>")
            st.markdown(f"<p class=\"card-label\">Take profit</p><p class=\"card-value\">{format_price(asset_data['take_profit'])}</p>")
            st.markdown(f"<p class=\"card-label\">R:R</p><p class=\"card-value\">{asset_data['risk_reward']:.2f}:1</p>")
        st.markdown("</div>", unsafe_allow_html=True)
    with middle:
        fig = plot_asset_history(history, asset_data)
        if fig:
            st.plotly_chart(fig, use_container_width=True)
        else:
            st.markdown("<div class=\"asset-card\"><p>No recent chart data available.</p></div>", unsafe_allow_html=True)
    with right:
        st.markdown(f"<div class=\"asset-card\">", unsafe_allow_html=True)
        st.markdown(f"<p class=\"card-label\">Score</p><p class=\"card-value\">{asset_data['score']}%</p>")
        st.markdown(f"<p class=\"card-label\">Confidence</p><p class=\"card-value\">{asset_data['confidence']}%</p>")
        st.markdown(f"<p class=\"card-label\">Market strength</p><p class=\"card-value\">{asset_data['market_strength']}</p>")
        st.markdown(f"<p class=\"card-label\">Whale status</p><p class=\"card-value\">{asset_data['whale_status']}</p>")
        st.markdown(f"<p class=\"card-label\">Session status</p><p class=\"card-value\">{asset_data['session_status']}</p>")
        st.markdown(f"<p class=\"card-label\">Macro status</p><p class=\"card-value\">{asset_data['macro_status']}</p>")
        st.markdown(f"<p class=\"card-label\">Reason</p><p class=\"card-value\">{asset_data['reasons']}</p>")
        st.markdown("</div>", unsafe_allow_html=True)


def build_summary_cards(results):
    cols = st.columns(len(results))
    for idx, asset_data in enumerate(results):
        with cols[idx]:
            status_class = {
                "BUY": "status-buy",
                "SELL": "status-sell",
                "WAIT": "status-wait",
                "NO TRADE": "status-no-trade",
                "PAUSED": "status-paused",
                "RISK LOCK": "status-paused",
            }.get(asset_data["signal"], "status-wait")
            st.markdown(
                f"<div class=\"asset-card\"><div class=\"asset-title\">{asset_data['name']}</div>"
                f"<div class=\"status-pill {status_class}\">{asset_data['signal']}</div>"
                f"<p class=\"card-label\">{format_price(asset_data['price'])}</p>"
                f"<p class=\"card-label\">{asset_data['active_source']}</p></div>",
                unsafe_allow_html=True,
            )


def main():
    st.markdown("# Institutional Smart-Money Execution Terminal")
    st.markdown("#### Live market intelligence for Gold, Bitcoin, Ethereum and major crypto flow")

    with st.sidebar:
        st.title("Terminal controls")
        account_balance = st.number_input("Account balance", min_value=1000.0, value=100000.0, step=1000.0, format="%.2f")
        risk_percent = st.slider("Risk % per trade", min_value=0.1, max_value=5.0, value=1.0, step=0.1)
        max_drawdown = st.slider("Max daily drawdown %", min_value=1, max_value=12, value=5)
        st.markdown("---")
        st.markdown("### Execution filter")
        st.markdown("Signal validity is refreshed every 10 seconds.")

    dxy_history = fetch_dxy()
    global_sentiment = safe_request("https://api.coingecko.com/api/v3/global")

    signals = []
    for key, config in ASSET_CONFIG.items():
        signals.append(build_asset_signal(key, config, dxy_history, global_sentiment))

    all_paused = all(signal["signal"] == "PAUSED" for signal in signals)
    if all_paused:
        st.markdown("<div class=\"status-pill status-paused\" style=\"width:100%; text-align:center; margin-bottom:20px;\">GLOBAL PAUSED — all live feeds are restoring</div>", unsafe_allow_html=True)

    build_summary_cards(signals)
    st.markdown("---")

    for key, config in ASSET_CONFIG.items():
        asset_data = st.session_state[CACHE_KEY].get(key, {})
        history = fetch_yahoo_history(config["primary_ticker"], period="14d", interval="15m") if asset_data else pd.DataFrame()
        render_asset_panel(asset_data, history)

    st.markdown("---")
    st.markdown(
        "<div style=\"padding:14px 16px; border-radius:16px; background:#07101c; color:#cbd5e1;\">"
        "Live refresh every 10 seconds. Signal engine is built to preserve asset independence and use fallback data when needed."
        "</div>",
        unsafe_allow_html=True,
    )


if __name__ == "__main__":
    main()
