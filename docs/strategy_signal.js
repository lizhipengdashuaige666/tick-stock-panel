// ========== ETF T+0 实时策略信号生成器 ==========
// 替代固定网格阈值(涨2.5%卖、跌1.5%买),使用技术指标动态判断

const STRATEGY_CONFIG = {
  // RSI策略参数
  rsi_period: 14,
  rsi_oversold: 30,    // RSI低于30视为超卖(买入信号)
  rsi_overbought: 70,  // RSI高于70视为超买(卖出信号)

  // 均线策略参数
  ma_fast: 5,          // 5分钟快线
  ma_slow: 20,         // 20分钟慢线

  // 波动率过滤
  min_volatility: 0.003,  // 最小波动率0.3%(避免横盘)
  max_volatility: 0.025,  // 最大波动率2.5%(避免巨震)

  // 止盈止损动态计算
  tp_multiplier: 1.5,  // 止盈 = ATR * 1.5
  sl_multiplier: 1.0   // 止损 = ATR * 1.0
};

// ========== 计算RSI指标 ==========
function calculateRSI(prices, period = 14) {
  if (prices.length < period + 1) return null;

  let gains = 0, losses = 0;
  for (let i = prices.length - period; i < prices.length; i++) {
    const change = prices[i] - prices[i - 1];
    if (change > 0) gains += change;
    else losses += Math.abs(change);
  }

  const avgGain = gains / period;
  const avgLoss = losses / period;
  if (avgLoss === 0) return 100;

  const rs = avgGain / avgLoss;
  return 100 - (100 / (1 + rs));
}

// ========== 计算移动平均线 ==========
function calculateMA(prices, period) {
  if (prices.length < period) return null;
  const sum = prices.slice(-period).reduce((a, b) => a + b, 0);
  return sum / period;
}

// ========== 计算ATR(真实波动幅度) ==========
function calculateATR(highPrices, lowPrices, closePrices, period = 14) {
  if (highPrices.length < period) return null;

  let tr = 0;
  for (let i = highPrices.length - period; i < highPrices.length; i++) {
    const high = highPrices[i];
    const low = lowPrices[i];
    const prevClose = i > 0 ? closePrices[i - 1] : closePrices[i];

    tr += Math.max(
      high - low,
      Math.abs(high - prevClose),
      Math.abs(low - prevClose)
    );
  }

  return tr / period;
}

// ========== 生成买入信号 ==========
function generateBuySignal(tickData) {
  const { code, name, prices, highs, lows } = tickData;

  // 1. 计算技术指标
  const rsi = calculateRSI(prices, STRATEGY_CONFIG.rsi_period);
  const maFast = calculateMA(prices, STRATEGY_CONFIG.ma_fast);
  const maSlow = calculateMA(prices, STRATEGY_CONFIG.ma_slow);
  const atr = calculateATR(highs, lows, prices, 14);

  if (!rsi || !maFast || !maSlow || !atr) {
    return null; // 数据不足
  }

  // 2. 计算当前波动率
  const currentPrice = prices[prices.length - 1];
  const volatility = atr / currentPrice;

  // 3. 判断买入条件(多条件组合)
  const conditions = {
    rsiOversold: rsi < STRATEGY_CONFIG.rsi_oversold,           // RSI超卖
    maGoldenCross: maFast > maSlow,                            // 快线上穿慢线
    volatilityOk: volatility >= STRATEGY_CONFIG.min_volatility
                  && volatility <= STRATEGY_CONFIG.max_volatility, // 波动率适中
    priceAboveSlow: currentPrice > maSlow * 0.995              // 价格接近或高于慢线
  };

  // 4. 至少满足3个条件才触发
  const passedCount = Object.values(conditions).filter(v => v).length;
  if (passedCount < 3) {
    return null;
  }

  // 5. 动态计算止盈止损
  const tp = currentPrice + (atr * STRATEGY_CONFIG.tp_multiplier);
  const sl = currentPrice - (atr * STRATEGY_CONFIG.sl_multiplier);

  return {
    type: 'buy',
    code,
    name,
    price: currentPrice,
    tp,
    sl,
    reason: `RSI:${rsi.toFixed(1)} | MA5>${MA20} | 波动率:${(volatility*100).toFixed(2)}%`,
    indicators: { rsi, maFast, maSlow, atr, volatility },
    conditions
  };
}

// ========== 生成卖出信号 ==========
function generateSellSignal(tickData, position) {
  if (!position) return null;

  const { prices, highs, lows } = tickData;
  const currentPrice = prices[prices.length - 1];

  // 1. 计算技术指标
  const rsi = calculateRSI(prices, STRATEGY_CONFIG.rsi_period);
  const maFast = calculateMA(prices, STRATEGY_CONFIG.ma_fast);
  const maSlow = calculateMA(prices, STRATEGY_CONFIG.ma_slow);

  if (!rsi || !maFast || !maSlow) return null;

  // 2. 判断卖出条件
  const conditions = {
    hitTP: currentPrice >= position.tp,                        // 触达止盈
    hitSL: currentPrice <= position.sl,                        // 触达止损
    rsiOverbought: rsi > STRATEGY_CONFIG.rsi_overbought,      // RSI超买
    maDeathCross: maFast < maSlow,                             // 快线下穿慢线
    profitEnough: (currentPrice - position.cost) / position.cost > 0.01  // 盈利>1%
  };

  // 3. 满足任一止盈止损条件,或(RSI超买+死叉+有盈利)
  const shouldSell = conditions.hitTP || conditions.hitSL ||
                     (conditions.rsiOverbought && conditions.maDeathCross && conditions.profitEnough);

  if (!shouldSell) return null;

  return {
    type: 'sell',
    code: position.code,
    name: position.name,
    price: currentPrice,
    reason: conditions.hitTP ? '触达止盈' :
            conditions.hitSL ? '触达止损' :
            `RSI:${rsi.toFixed(1)}超买+死叉`,
    pnl: (currentPrice - position.cost) * position.shares,
    pnlPct: ((currentPrice / position.cost - 1) * 100).toFixed(2) + '%'
  };
}

// ========== 模拟实时行情数据(供测试用) ==========
function generateMockTickData(code) {
  const basePrice = {
    '159915': 1.021,
    '513050': 0.892,
    '159949': 1.234,
    '512690': 1.456,
    '512480': 0.678,
    '515790': 2.134
  }[code] || 1.0;

  // 生成30个tick(模拟30分钟分钟线)
  const prices = [];
  const highs = [];
  const lows = [];

  let price = basePrice;
  for (let i = 0; i < 30; i++) {
    // 随机波动 ±0.5%
    const change = price * (Math.random() - 0.5) * 0.01;
    price = Math.max(price + change, basePrice * 0.95); // 最多跌5%
    price = Math.min(price, basePrice * 1.05);           // 最多涨5%

    const high = price * (1 + Math.random() * 0.003);
    const low = price * (1 - Math.random() * 0.003);

    prices.push(price);
    highs.push(high);
    lows.push(low);
  }

  return { code, prices, highs, lows };
}

// ========== 策略主循环(实盘接入实时行情) ==========
class StrategyEngine {
  constructor() {
    this.watchList = ['159915', '513050', '159949', '512690', '512480', '515790'];
    this.currentPosition = null;
    this.tickDataCache = {}; // 缓存各ETF的tick数据
  }

  // 更新行情数据(实盘时接入websocket推送)
  updateTick(code, tick) {
    if (!this.tickDataCache[code]) {
      this.tickDataCache[code] = { code, prices: [], highs: [], lows: [] };
    }

    const data = this.tickDataCache[code];
    data.prices.push(tick.price);
    data.highs.push(tick.high);
    data.lows.push(tick.low);

    // 只保留最近50个tick
    if (data.prices.length > 50) {
      data.prices.shift();
      data.highs.shift();
      data.lows.shift();
    }
  }

  // 检查信号(每个tick触发一次)
  checkSignal() {
    // 如果有持仓,优先检查卖出信号
    if (this.currentPosition) {
      const code = this.currentPosition.code;
      const tickData = this.tickDataCache[code];
      if (tickData) {
        const sellSignal = generateSellSignal(tickData, this.currentPosition);
        if (sellSignal) return sellSignal;
      }
    }

    // 无持仓时,扫描买入信号
    for (const code of this.watchList) {
      const tickData = this.tickDataCache[code];
      if (tickData) {
        const buySignal = generateBuySignal(tickData);
        if (buySignal) return buySignal;
      }
    }

    return null;
  }

  // 模拟测试(生成模拟买入信号)
  simulateSignal() {
    const code = this.watchList[Math.floor(Math.random() * this.watchList.length)];
    const mockData = generateMockTickData(code);

    // 人为制造超卖条件(RSI < 30)
    const prices = mockData.prices;
    for (let i = prices.length - 10; i < prices.length; i++) {
      prices[i] *= 0.98; // 连续下跌
    }

    mockData.name = {
      '159915': '创业板ETF',
      '513050': '中概互联',
      '159949': '创业板50',
      '512690': '酒ETF',
      '512480': '半导体',
      '515790': '光伏ETF'
    }[code];

    return generateBuySignal(mockData);
  }
}

// 导出供live.html使用
if (typeof window !== 'undefined') {
  window.StrategyEngine = StrategyEngine;
  window.generateBuySignal = generateBuySignal;
  window.generateSellSignal = generateSellSignal;
}
