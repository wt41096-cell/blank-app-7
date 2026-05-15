import streamlit as st
from streamlit_autorefresh import st_autorefresh
import yfinance as yf
import requests
import pandas as pd
import numpy as np
import plotly.graph_objects as go
from datetime import datetime, timedelta, timezone

st.set_page_config(
    page_title="Short-Term Scalp Terminal",
    layout="wide",
    initial_sidebar_state="collapsed",
)

st_autorefresh(interval=10_000, key="terminal_refresh")

ASSET_CONFIG = {
    "GOLD": {
        "display": "Gold",
        "primary_ticker": "GC=F",
        "fallback_ticker": "GLD",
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


def normalize_datetime_index(index):
    converted = pd.to_datetime(index, utc=True)
    if getattr(converted, "tz", None) is None:
        return converted.tz_localize(timezone.utc)
    return converted.tz_convert(timezone.utc)


def is_recent_history(history, max_age_seconds=60):
    if history.empty:
        return False
    last = history.index.max()
    if last.tzinfo is None:
        last = last.tz_localize(timezone.utc)
    now = datetime.now(timezone.utc)
    return abs((now - last).total_seconds()) <= max_age_seconds


def fetch_binance_klines(symbol, interval="1m", limit=45):
    if not symbol:
        return pd.DataFrame()
    data = safe_request("https://api.binance.com/api/v3/klines", params={"symbol": symbol, "interval": interval, "limit": limit})
    if not isinstance(data, list) or not data:
        return pd.DataFrame()

    columns = [
        "Open time", "Open", "High", "Low", "Close", "Volume", "Close time",
        "Quote asset volume", "Number of trades", "Taker buy base asset volume",
        "Taker buy quote asset volume", "Ignore"
    ]
    df = pd.DataFrame(data, columns=columns)
    df["Open time"] = pd.to_datetime(df["Open time"], unit="ms", utc=True)
    df = df.set_index("Open time")
    for col in ["Open", "High", "Low", "Close", "Volume"]:
        df[col] = df[col].astype(float)
    return df[["Open", "High", "Low", "Close", "Volume"]]


def get_short_term_chart_window_minutes(timeframe):
    window_map = {
        "10m": 30,
        "15m": 45,
        "20m": 60,
        "30m": 90,
    }
    return window_map.get(timeframe, 90)


def fetch_short_term_history(ticker, timeframe=None, binance_symbol=None):
    if not ticker and not binance_symbol:
        return pd.DataFrame()

    fallback_history = pd.DataFrame()
    if binance_symbol:
        history = fetch_binance_klines(binance_symbol, interval="1m", limit=45)
        if not history.empty:
            if timeframe:
                cutoff = history.index.max() - timedelta(minutes=get_short_term_chart_window_minutes(timeframe))
                history = history[history.index >= cutoff]
            history = history.tail(45)
            if is_recent_history(history, max_age_seconds=75):
                return history
            fallback_history = history

    for interval in ["1m", "5m"]:
        history = fetch_yahoo_history(ticker, period="1d", interval=interval)
        if history.empty:
            continue

        history.index = normalize_datetime_index(history.index)
        history = history.sort_index()
        if timeframe:
            cutoff = history.index.max() - timedelta(minutes=get_short_term_chart_window_minutes(timeframe))
            history = history[history.index >= cutoff]

        if history.empty:
            continue
        if len(history) > 45:
            history = history.tail(45)

        if is_recent_history(history, max_age_seconds=75 if interval == "1m" else 300):
            return history
        if fallback_history.empty:
            fallback_history = history

    return fallback_history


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


def compute_orderflow_factors(history):
    factors = {
        "bos": False,
        "fvg": False,
        "order_block": False,
    }
    if history.empty or len(history) < 6:
        return factors

    last = history.iloc[-1]
    previous = history.iloc[-2]
    recent_high = history["High"].iloc[-6:-1].max()
    recent_low = history["Low"].iloc[-6:-1].min()
    body = abs(last["Close"] - last["Open"])
    canopy = last["High"] - last["Low"]

    factors["bos"] = last["Close"] > recent_high or last["Close"] < recent_low
    factors["fvg"] = abs(last["Open"] - previous["Close"]) > (canopy * 0.3)
    factors["order_block"] = body > (canopy * 0.6)
    return factors


def calculate_smart_timeframe(atr, market_strength, session_status, trend_speed, momentum):
    """
    Calculate optimal timeframe and signal type based on market conditions.
    SHORT-TERM SCALP ONLY: Returns only 10m, 15m, 20m, 30m timeframes.
    Returns: (timeframe, signal_type, validity_minutes)
    """
    # Short-term scalp timeframes only
    validity_map = {
        "10m": 10,
        "15m": 15,
        "20m": 20,
        "30m": 30,
    }
    
    # Highest volatility/momentum -> 10m (fastest scalp)
    if atr and atr > 0.015 and abs(momentum) > 1.5:
        timeframe = "10m"
        signal_type = "RAPID_SCALP"
    # Strong momentum -> 15m
    elif abs(momentum) > 1.0:
        timeframe = "15m"
        signal_type = "FAST_SCALP"
    # Active session and good strength -> 20m
    elif session_status in ["NY / London active", "New York session", "London session"] and market_strength == "Strong":
        timeframe = "20m"
        signal_type = "SCALP"
    # Moderate conditions -> 30m
    elif trend_speed > 0.5:
        timeframe = "30m"
        signal_type = "SCALP"
    # Default -> 30m scalp
    else:
        timeframe = "30m"
        signal_type = "SCALP"
    
    validity_minutes = validity_map[timeframe]
    return timeframe, signal_type, validity_minutes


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


def run_signal_validation():
    tests = [
        {"score": 82, "macro": True, "bias": "bull", "expected": "BUY"},
        {"score": 82, "macro": True, "bias": "bear", "expected": "SELL"},
        {"score": 60, "macro": True, "bias": "bull", "expected": "SETUP FORMING"},
        {"score": 45, "macro": True, "bias": "bull", "expected": "WAIT"},
        {"score": 20, "macro": True, "bias": "bull", "expected": "NO TRADE"},
    ]
    for test in tests:
        signal = determine_signal(test["score"], test["macro"], test["bias"])
        if signal != test["expected"]:
            raise AssertionError(f"Signal validation failed: {signal} != {test['expected']}")


def run_data_validation():
    for key, config in ASSET_CONFIG.items():
        history = fetch_short_term_history(config["primary_ticker"], timeframe=None, binance_symbol=config.get("binance_symbol"))
        if history.empty:
            history = fetch_short_term_history(config.get("fallback_ticker"), timeframe=None)
        if history.empty:
            raise AssertionError(f"Data missing for {key}")
        if not is_recent_history(history, max_age_seconds=90):
            if "startup_diagnostics" not in st.session_state:
                st.session_state["startup_diagnostics"] = {"issues": []}
            st.session_state["startup_diagnostics"]["issues"].append(f"Stale data for {key}")


def run_chart_validation():
    expected = {"10m": 30, "15m": 45, "20m": 60, "30m": 90}
    for timeframe, window in expected.items():
        if get_short_term_chart_window_minutes(timeframe) != window:
            raise AssertionError(f"Chart window mismatch for {timeframe}")
    if not callable(plot_asset_history):
        raise AssertionError("Chart render function missing")


def run_ui_validation():
    with open(__file__, "r", encoding="utf-8") as fh:
        source = fh.read()
    div_count = source.count("<div")
    end_div_count = source.count("</div>")
    if div_count > 1 or end_div_count > 1:
        raise AssertionError("Visible raw HTML found in UI source")


def determine_signal(score, macro_safe, bias):
    if score >= 75 and macro_safe:
        return "BUY" if bias == "bull" else "SELL"
    if score >= 55:
        return "SETUP FORMING"
    if score >= 35:
        return "WAIT"
    return "NO TRADE"


def run_startup_diagnostics():
    results = {"data": True, "signal": True, "chart": True, "ui": True, "issues": []}
    try:
        run_data_validation()
    except Exception as exc:
        results["data"] = False
        results["issues"].append(str(exc))
    try:
        run_signal_validation()
    except Exception as exc:
        results["signal"] = False
        results["issues"].append(str(exc))
    try:
        run_chart_validation()
    except Exception as exc:
        results["chart"] = False
        results["issues"].append(str(exc))
    try:
        run_ui_validation()
    except Exception as exc:
        results["ui"] = False
        results["issues"].append(str(exc))
    st.session_state["startup_diagnostics"] = results
    return results


def score_market(asset, payload):
    score = 0
    score += 18 if payload.get("structure_favor") else 0
    score += 16 if payload.get("mtfa_bull") else 0
    score += 14 if payload.get("volume_support") else 0
    score += 12 if payload.get("whale_support") else 0
    score += 10 if payload.get("macro_safe") else 0
    score += 10 if payload.get("dxy_support") else 0
    score += 10 if payload.get("session_active") else 0
    score += 10 if payload.get("trend_strength") else 0
    score += 8 if payload.get("bos") else 0
    score += 8 if payload.get("order_block") else 0
    score += 8 if payload.get("fvg") else 0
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
        "signal_display": "PAUSED",
        "timeframe": None,
        "signal_type": None,
        "validity_minutes": None,
        "expiry_time": None,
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
            market_history = fetch_short_term_history(config["primary_ticker"], timeframe=None)
            if not market_history.empty:
                price = float(market_history["Close"].iloc[-1])
                source_label = config["primary_ticker"]
            else:
                market_history = fetch_short_term_history(config["fallback_ticker"], timeframe=None)
                if not market_history.empty:
                    price = float(market_history["Close"].iloc[-1])
                    source_label = config["fallback_ticker"]
        else:
            binance_data = fetch_binance_ticker(config["binance_symbol"])
            if binance_data and binance_data.get("lastPrice"):
                price = float(binance_data["lastPrice"])
                source_label = "Binance"
            cg_data = fetch_coingecko_market(config["coingecko_id"])
            market_history = fetch_short_term_history(config["primary_ticker"], timeframe=None, binance_symbol=config.get("binance_symbol"))
            if market_history.empty:
                market_history = fetch_short_term_history(config["primary_ticker"], timeframe=None)

        if price is None and not market_history.empty:
            price = float(market_history["Close"].iloc[-1])
            source_label = source_label or config["primary_ticker"]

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
        orderflow = compute_orderflow_factors(market_history)

        payload = {
            "structure_favor": structure_favor,
            "mtfa_bull": mtfa_bull,
            "volume_support": volume_alert,
            "whale_support": whale_status in ["Whale accumulation", "Bid-side pressure"],
            "macro_safe": macro_safe,
            "dxy_support": dxy_support,
            "session_active": session_active,
            "trend_strength": trend_strength,
            "bos": orderflow["bos"],
            "order_block": orderflow["order_block"],
            "fvg": orderflow["fvg"],
        }
        score = score_market(key, payload)

        # Calculate smart timeframe
        trend_speed = abs(levels.get("momentum", 0))
        timeframe, signal_type, validity_minutes = calculate_smart_timeframe(
            atr,
            result["market_strength"],
            result["session_status"],
            trend_speed,
            levels.get("momentum", 0)
        )

        bias = "bull" if trend_score else "bear"
        signal = determine_signal(score, macro_safe, bias)

        # Add timeframe to signal display
        signal_display = f"{signal} ({timeframe})" if signal != "PAUSED" else signal

        entry = price * (0.998 if signal == "BUY" else 1.002) if price else None
        stop_loss = price - atr if signal == "BUY" else price + atr if price else None
        take_profit = price + 2 * atr if signal == "BUY" else price - 2 * atr if price else None
        if signal in ["WAIT", "SETUP FORMING"]:
            entry = price
            stop_loss = price - atr * 0.9 if price else None
            take_profit = price + atr * 1.7 if price else None

        risk_reward = abs((take_profit - entry) / (entry - stop_loss)) if entry and stop_loss and take_profit else None
        trend_label = "Bullish" if bias == "bull" else "Bearish"

        # Calculate expiry time
        expiry_time = latest_update + timedelta(minutes=validity_minutes) if latest_update else None

        result.update(
            {
                "signal": signal,
                "signal_display": signal_display,
                "timeframe": timeframe,
                "signal_type": signal_type,
                "validity_minutes": validity_minutes,
                "expiry_time": expiry_time,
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

    candlestick = go.Candlestick(
        x=history.index,
        open=history["Open"],
        high=history["High"],
        low=history["Low"],
        close=history["Close"],
        increasing_line_color="#22c55e",
        decreasing_line_color="#ef4444",
        showlegend=False,
        name="Candles",
    )
    price_line = go.Scatter(
        x=history.index,
        y=history["Close"],
        mode="lines",
        line=dict(color="#7dd3fc", width=1.5),
        name="Price",
        hovertemplate="%{x|%H:%M} <br> $%{y:.2f}<extra></extra>",
    )
    fig = go.Figure(data=[candlestick, price_line])

    latest_time = history.index[-1]
    latest_price = history["Close"].iloc[-1]
    fig.add_vline(x=latest_time, line=dict(color="#fde047", dash="dash"), opacity=0.6)
    fig.add_trace(
        go.Scatter(
            x=[latest_time],
            y=[latest_price],
            mode="markers+text",
            marker=dict(size=10, color="#facc15", line=dict(width=2, color="#ffffff")),
            text=["Signal"],
            textposition="top center",
            showlegend=False,
            hovertemplate="Current: $%{y:.2f}<extra></extra>",
        )
    )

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
        xaxis=dict(
            showgrid=False,
            showspikes=True,
            spikecolor="#64748b",
            rangeslider=dict(visible=False),
            type="date",
            tickformat="%H:%M",
            tickmode="auto",
            nticks=8,
            tickfont=dict(size=11),
        ),
        yaxis=dict(showgrid=False, showspikes=True, spikecolor="#64748b"),
        height=360,
    )
    return fig


def format_price(value):
    return f"${value:,.2f}" if value is not None else "-"


def render_asset_panel(asset_data, history):
    status = asset_data["signal"]
    status_class = {
        "BUY": "status-buy",
        "SELL": "status-sell",
        "SETUP FORMING": "status-wait",
        "WAIT": "status-wait",
        "NO TRADE": "status-no-trade",
        "PAUSED": "status-paused",
        "RISK LOCK": "status-paused",
    }.get(status, "status-wait")
    status_label = asset_data.get("signal_display", status)

    # Calculate expiry countdown
    expiry_text = ""
    if asset_data.get("expiry_time"):
        now = datetime.now(timezone.utc)
        remaining = asset_data["expiry_time"] - now
        if remaining.total_seconds() > 0:
            minutes = int(remaining.total_seconds() / 60)
            if minutes > 0:
                expiry_text = f"⏱ {minutes}m remaining"
            else:
                expiry_text = "⏱ Expiring now"
        else:
            expiry_text = "⏱ Expired"

    left, middle, right = st.columns([1, 1.8, 1])
    
    with left:
        with st.container(border=True):
            st.markdown(f"### {asset_data['name']}")
            st.caption(f"{asset_data['active_source']} • {asset_data['last_update'].strftime('%H:%M:%S UTC') if asset_data['last_update'] else 'n/a'}")
            
            # Status badge
            st.markdown(f"**Signal:** {status_label}")
            if expiry_text:
                st.markdown(f"**Expires:** {expiry_text}")
            st.markdown(f"**Timeframe:** {asset_data.get('timeframe', 'n/a')}")
            st.markdown(f"**Score:** {asset_data['score']}  •  **Confidence:** {asset_data['confidence']}%")
            st.markdown(f"**Current Price:** {format_price(asset_data['price'])}")
            st.markdown(f"**Trend:** {asset_data['trend']}")
            
            if asset_data.get("signal_type"):
                st.markdown(f"**Signal Type:** {asset_data['signal_type']}")
            
            if asset_data["signal"] not in ["PAUSED", "WAIT", "SETUP FORMING", "NO TRADE"]:
                st.markdown(f"**Entry:** {format_price(asset_data['entry'])}")
                st.markdown(f"**Stop Loss:** {format_price(asset_data['stop_loss'])}")
                st.markdown(f"**Take Profit:** {format_price(asset_data['take_profit'])}")
                st.markdown(f"**R:R:** {asset_data['risk_reward']:.2f}:1")
    
    with middle:
        fig = plot_asset_history(history, asset_data)
        if fig:
            st.plotly_chart(fig, use_container_width=True)
        else:
            with st.container(border=True):
                st.info("No recent chart data available.")
    
    with right:
        with st.container(border=True):
            st.markdown(f"**Score:** {asset_data['score']}%")
            st.markdown(f"**Confidence:** {asset_data['confidence']}%")
            st.markdown(f"**Market Strength:** {asset_data['market_strength']}")
            st.markdown(f"**Whale Status:** {asset_data['whale_status']}")
            st.markdown(f"**Session:** {asset_data['session_status']}")
            st.markdown(f"**Macro:** {asset_data['macro_status']}")
            if asset_data.get("timeframe"):
                st.markdown(f"**Timeframe:** {asset_data['timeframe']}")
            st.markdown(f"**Reason:** {asset_data['reasons']}")


def build_summary_cards(results):
    cols = st.columns(len(results))
    for idx, asset_data in enumerate(results):
        with cols[idx]:
            status_class = {
                "BUY": "status-buy",
                "SELL": "status-sell",
                "SETUP FORMING": "status-wait",
                "WAIT": "status-wait",
                "NO TRADE": "status-no-trade",
                "PAUSED": "status-paused",
                "RISK LOCK": "status-paused",
            }.get(asset_data["signal"], "status-wait")
            signal_display = asset_data.get("signal_display", asset_data["signal"])
            
            with st.container(border=True):
                st.markdown(f"### {asset_data['name']}")
                st.markdown(f"**{signal_display}**")
                st.markdown(f"Score: {asset_data['score']}  •  Confidence: {asset_data['confidence']}%")
                if asset_data.get("timeframe"):
                    st.markdown(f"Timeframe: {asset_data['timeframe']}")
                if asset_data.get("expiry_time"):
                    now = datetime.now(timezone.utc)
                    remaining = asset_data["expiry_time"] - now
                    if remaining.total_seconds() > 0:
                        minutes = int(remaining.total_seconds() / 60)
                        st.markdown(f"Expires in: {minutes}m")
                st.caption(f"{format_price(asset_data['price'])}")
                st.caption(f"{asset_data['active_source']}")


def main():
    st.markdown("# Short-Term Scalp Terminal")
    st.markdown("#### Fast intraday execution • 10m-30m timeframes • High-frequency signals")

    with st.sidebar:
        st.title("Terminal Controls")
        account_balance = st.number_input("Account balance", min_value=1000.0, value=100000.0, step=1000.0, format="%.2f")
        risk_percent = st.slider("Risk % per trade", min_value=0.1, max_value=5.0, value=1.0, step=0.1)
        max_drawdown = st.slider("Max daily drawdown %", min_value=1, max_value=12, value=5)
        st.markdown("---")
        st.markdown("### Short-Term Settings")
        st.markdown("📊 Signal validity: 10-30 minutes only")
        st.markdown("⏱️ Auto-refresh: Every 10 seconds")
        st.markdown("🎯 Focus: Scalp trades only")

    if "startup_checked" not in st.session_state:
        run_startup_diagnostics()
        st.session_state["startup_checked"] = True

    dxy_history = fetch_dxy()
    global_sentiment = safe_request("https://api.coingecko.com/api/v3/global")

    signals = []
    for key, config in ASSET_CONFIG.items():
        signals.append(build_asset_signal(key, config, dxy_history, global_sentiment))

    all_paused = all(signal["signal"] == "PAUSED" for signal in signals)
    if all_paused:
        st.warning("🔄 GLOBAL PAUSED — restoring live feeds", icon="⚠️")

    build_summary_cards(signals)
    st.markdown("---")

    for key, config in ASSET_CONFIG.items():
        asset_data = st.session_state[CACHE_KEY].get(key, {})
        history = fetch_short_term_history(config["primary_ticker"], asset_data.get("timeframe")) if asset_data else pd.DataFrame()
        render_asset_panel(asset_data, history)

    st.markdown("---")
    st.info(
        "📡 **Live Refresh Every 10 Seconds** — Built for fast intraday scalp trading. Signals expire in 10-30 minutes. "
        "All feeds use fallback data when needed for continuous operation.",
        icon="ℹ️"
    )


if __name__ == "__main__":
    main()
