import streamlit as st
import yfinance as yf
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import twstock
from FinMind.data import DataLoader

# --- 1. 網站基本設定 (名稱改回第一版) ---
st.set_page_config(page_title="台股爆大量偵測", layout="wide")
st.title("📈 台股量能偵測與 K 線圖") 

# 🔥 Session State (記憶體) 🔥
if 'has_run' not in st.session_state:
    st.session_state.has_run = False
if 'target_stock' not in st.session_state:
    st.session_state.target_stock = ""

# --- 函式：股票代號翻譯機 ---
def get_stock_code(user_input):
    user_input = user_input.strip()
    if user_input.isdigit():
        return user_input
    for code in twstock.codes:
        if twstock.codes[code].name == user_input:
            return code
    return None

# --- 函式：計算 KD 指標 ---
def calculate_kd(df, period=9):
    low_min = df['Low'].rolling(window=period).min()
    high_max = df['High'].rolling(window=period).max()
    df['RSV'] = 100 * (df['Close'] - low_min) / (high_max - low_min)
    df['RSV'] = df['RSV'].fillna(50) 

    k_list = []
    d_list = []
    k_curr, d_curr = 50, 50 
    
    for rsv in df['RSV']:
        k_curr = (2/3) * k_curr + (1/3) * rsv
        d_curr = (2/3) * d_curr + (1/3) * k_curr
        k_list.append(k_curr)
        d_list.append(d_curr)
        
    df['K'] = k_list
    df['D'] = d_list
    return df

# --- 2. 左側設定區 ---
with st.sidebar:
    st.header("參數設定")
    user_input = st.text_input("輸入台股代號或名稱 (例如: 鴻海)", "2330") 
    days_input = st.slider("顯示幾天的圖表?", 60, 365, 120)
    
    st.subheader("策略參數")
    ma_short = st.number_input("短期均線 (5日)", value=5)
    ma_long = st.number_input("長期均線 (20日)", value=20)
    vol_multiplier = st.slider("爆大量倍數", 1.5, 5.0, 2.0)

    st.markdown("---")
    show_basic_info = st.checkbox("顯示基本面健檢 (P/E, 殖利率)")
    
    if show_basic_info:
        current_check_stock = st.session_state.target_stock if st.session_state.has_run else user_input
        target_code_info = get_stock_code(current_check_stock)
        
        if target_code_info:
            try:
                stock_obj = yf.Ticker(f"{target_code_info}.TW")
                info = stock_obj.info
                if 'currentPrice' not in info:
                     stock_obj = yf.Ticker(f"{target_code_info}.TWO")
                     info = stock_obj.info
                
                price = info.get('currentPrice', info.get('regularMarketPrice', 'N/A'))
                pe = info.get('trailingPE', 'N/A')
                dy = info.get('dividendYield', 0)
                
                col1, col2 = st.columns(2)
                col1.metric("股價", f"{price}")
                col2.metric("本益比", f"{pe}")
                
                if dy and dy != 'N/A':
                    st.metric("殖利率", f"{round(dy * 100, 2)} %")
                else:
                    st.metric("殖利率", "N/A")
            except:
                st.caption("暫無基本面資料")

# --- 主程式邏輯 ---
if st.button("開始分析"):
    target_code = get_stock_code(user_input)
    if target_code:
        st.session_state.has_run = True
        st.session_state.target_stock = target_code
    else:
        st.error(f"❌ 找不到【{user_input}】！")

if st.session_state.has_run:
    target_code = st.session_state.target_stock
    stock_name = target_code
    if target_code in twstock.codes:
        stock_name = twstock.codes[target_code].name
    
    st.header(f"🎫 {target_code} - {stock_name}")

    try:
        # 抓股價
        with st.spinner('AI 正在運算中...'):
            fetch_days = days_input + 60 
            stock_id_tw = f"{target_code}.TW"
            df = yf.download(stock_id_tw, period=f"{fetch_days}d")
            
            if len(df) == 0:
                stock_id_tw = f"{target_code}.TWO"
                df = yf.download(stock_id_tw, period=f"{fetch_days}d")
        
        if len(df) == 0:
            st.error(f"找不到資料。")
        else:
            if isinstance(df.columns, pd.MultiIndex):
                df.columns = df.columns.get_level_values(0)

            # 抓籌碼
            try:
                api = DataLoader()
                start_date = df.index[0].strftime('%Y-%m-%d')
                df_inst = api.taiwan_stock_institutional_investors(stock_id=target_code, start_date=start_date)
                
                if not df_inst.empty:
                    df_inst['net_buy'] = df_inst['buy'] - df_inst['sell']
                    df_pivot = df_inst.pivot(index='date', columns='name', values='net_buy')
                    df_pivot.index = pd.to_datetime(df_pivot.index)
                    
                    # 確保三大法人 (包含自營商) 都有
                    expected_cols = ['Foreign_Investor', 'Investment_Trust', 'Dealer_Self']
                    for col in expected_cols:
                        if col not in df_pivot.columns: df_pivot[col] = 0
                    
                    df = df.join(df_pivot)
                    df[expected_cols] = df[expected_cols].fillna(0)
            except:
                pass 

            # --- 計算指標 ---
            df['MA_Short'] = df['Close'].rolling(window=ma_short).mean()
            df['MA_Long'] = df['Close'].rolling(window=ma_long).mean()
            buy_signal = (df['MA_Short'] > df['MA_Long']) & (df['MA_Short'].shift(1) <= df['MA_Long'].shift(1))
            sell_signal = (df['MA_Short'] < df['MA_Long']) & (df['MA_Short'].shift(1) >= df['MA_Long'].shift(1))
            df['Vol_MA'] = df['Volume'].rolling(window=5).mean()
            df['Is_Explode'] = df['Volume'] > (vol_multiplier * df['Vol_MA'])
            df = calculate_kd(df)

            df = df.tail(days_input)
            buy_signal = buy_signal.tail(days_input)
            sell_signal = sell_signal.tail(days_input)

            # --- 繪圖 (4層) ---
            fig = make_subplots(rows=4, cols=1, shared_xaxes=True, 
                                vertical_spacing=0.03, row_heights=[0.5, 0.15, 0.15, 0.2],
                                subplot_titles=("股價 & 均線", "成交量", "KD 指標", "三大法人籌碼"))

            # Row 1: K線
            fig.add_trace(go.Candlestick(x=df.index, open=df['Open'], high=df['High'], low=df['Low'], close=df['Close'], name="K線"), row=1, col=1)
            fig.add_trace(go.Scatter(x=df.index, y=df['MA_Short'], line=dict(color='orange', width=1), name=f"{ma_short}日線"), row=1, col=1)
            fig.add_trace(go.Scatter(x=df.index, y=df['MA_Long'], line=dict(color='green', width=1), name=f"{ma_long}日線"), row=1, col=1)
            
            if not df.index[buy_signal].empty:
                fig.add_trace(go.Scatter(x=df.index[buy_signal], y=df.loc[buy_signal, 'Low']*0.98, mode='markers', marker=dict(symbol='triangle-up', size=12, color='purple'), name='買進'), row=1, col=1)
            if not df.index[sell_signal].empty:
                fig.add_trace(go.Scatter(x=df.index[sell_signal], y=df.loc[sell_signal, 'High']*1.02, mode='markers', marker=dict(symbol='triangle-down', size=12, color='green'), name='賣出'), row=1, col=1)

            # Row 2: 成交量
            colors_vol = ['red' if x else 'gray' for x in df['Is_Explode']]
            fig.add_trace(go.Bar(x=df.index, y=df['Volume'], marker_color=colors_vol, name="成交量"), row=2, col=1)

            # Row 3: KD
            fig.add_trace(go.Scatter(x=df.index, y=df['K'], line=dict(color='orange', width=1.5), name="K值"), row=3, col=1)
            fig.add_trace(go.Scatter(x=df.index, y=df['D'], line=dict(color='blue', width=1.5), name="D值"), row=3, col=1)
            fig.add_shape(type="line", x0=df.index[0], x1=df.index[-1], y0=80, y1=80, line=dict(color="gray", dash="dash"), row=3, col=1)
            fig.add_shape(type="line", x0=df.index[0], x1=df.index[-1], y0=20, y1=20, line=dict(color="gray", dash="dash"), row=3, col=1)

            # Row 4: 法人 (外資/投信/自營商)
            if 'Foreign_Investor' in df.columns:
                fig.add_trace(go.Bar(x=df.index, y=df['Foreign_Investor'], name="外資", marker_color='blue'), row=4, col=1)
            if 'Investment_Trust' in df.columns:
                fig.add_trace(go.Bar(x=df.index, y=df['Investment_Trust'], name="投信", marker_color='purple'), row=4, col=1)
            if 'Dealer_Self' in df.columns:
                fig.add_trace(go.Bar(x=df.index, y=df['Dealer_Self'], name="自營商", marker_color='#008B8B'), row=4, col=1)

            fig.update_layout(xaxis_rangeslider_visible=False, height=1000)
            st.plotly_chart(fig, use_container_width=True)

    except Exception as e:
        st.error(f"程式發生錯誤: {e}")