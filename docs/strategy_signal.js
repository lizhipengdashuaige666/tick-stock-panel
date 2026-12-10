// ========== ETF T+0 策略信号引擎 (重构版) ==========
// 核心原则:
//   买点 = 在支撑位附近 + 技术指标确认
//   卖点 = 在压力位附近 + 技术指标确认
//   止损 = 支撑位下方 (支撑破了就说明判断错了)
//   止盈 = 压力位下方 (到阻力就减仓,而不是突破后追)
//   盈亏比 >= 2:1 才允许入场
//
// 依赖: price_structure.js (需先加载)

const SIGNAL_CONFIG = {
  // RSI
  rsi_period: 14,
  rsi_oversold: 35,       // 超卖: 普通行情用30,ETF流动性差用35更安全
  rsi_overbought: 65,

  // 均线
  ma_fast: 5,
  ma_slow: 20,

  // 进场距离: 距支撑位多远以内才允许买
  entry_support_threshold: 0.012,   // 支撑位上方1.2%以内
  entry_resist_threshold: 0.012,    // 压力位下方1.2%以内

  // 假金叉过滤: 均线斜率必须 > 0
  ma_slope_min: 0.0001,

  // 盈亏比下限
  min_rr: 2.0,

  // 止损缓冲: 支撑位下方多少作为止损
  sl_buffer: 0.003,   // 0.3%

  // 止盈缓冲: 压力位下方多少止盈
  tp_buffer: 0.003
};

// ========== RSI ==========
function calcRSI(prices, period = 14) {
  if (prices.length < period + 1) return null;
  let gains = 0, losses = 0;
  for (let i = prices.length - period; i < prices.length; i++) {
    const d = prices[i] - prices[i - 1];
    if (d > 0) gains += d; else losses -= d;
  }
  const ag = gains / period, al = losses / period;
  if (al === 0) return 100;
  return 100 - 100 / (1 + ag / al);
}

// ========== 移动均线 + 斜率 ==========
function calcMA(prices, period) {
  if (prices.length < period) return null;
  return prices.slice(-period).reduce((a, b) => a + b, 0) / period;
}

function calcMASlope(prices, period) {
  // 用最近两个MA值的差判断斜率方向
  if (prices.length < period + 1) return null;
  const ma1 = calcMA(prices, period);
  const ma2 = calcMA(prices.slice(0, -1), period);
  if (!ma1 || !ma2) return null;
  return ma1 - ma2;
}

// ========== 假金叉检测 ==========
// 金叉发生时,快线斜率必须向上,且价格在慢线上方
function isValidGoldenCross(prices, maFast, maSlow) {
  const slopeFast = calcMASlope(prices, SIGNAL_CONFIG.ma_fast);
  if (!slopeFast || slopeFast < SIGNAL_CONFIG.ma_slope_min) return false;    // 快线没有向上斜率=假金叉
  if (maFast <= maSlow) return false;                                         // 快线没有在慢线上方
  const curPrice = prices[prices.length - 1];
  if (curPrice < maSlow) return false;                                        // 价格跌回慢线下方=金叉无效
  return true;
}

// ========== 布林带 ==========
function calcBollinger(prices, period = 20, multiplier = 2) {
  if (prices.length < period) return null;
  const slice = prices.slice(-period);
  const mid = slice.reduce((a, b) => a + b, 0) / period;
  const variance = slice.reduce((s, p) => s + Math.pow(p - mid, 2), 0) / period;
  const std = Math.sqrt(variance);
  return { upper: mid + multiplier * std, mid, lower: mid - multiplier * std, std };
}

// ========== 量价背离检测 (简化版) ==========
// 价格创新高但成交量萎缩 = 顶背离 (卖出信号增强)
// 价格创新低但成交量萎缩 = 底背离 (买入信号增强)
function detectVolumeDivergence(prices, volumes) {
  if (!volumes || volumes.length < 5) return { top: false, bottom: false };
  const n = 5;
  const recentPrices = prices.slice(-n);
  const recentVols = volumes.slice(-n);
  const prevPrices = prices.slice(-n * 2, -n);
  const prevVols = volumes.slice(-n * 2, -n);
  if (prevPrices.length < n) return { top: false, bottom: false };

  const curHighPrice = Math.max(...recentPrices);
  const prevHighPrice = Math.max(...prevPrices);
  const curAvgVol = recentVols.reduce((a, b) => a + b, 0) / n;
  const prevAvgVol = prevVols.reduce((a, b) => a + b, 0) / n;

  const curLowPrice = Math.min(...recentPrices);
  const prevLowPrice = Math.min(...prevPrices);

  return {
    top: curHighPrice > prevHighPrice && curAvgVol < prevAvgVol * 0.8,    // 顶背离
    bottom: curLowPrice < prevLowPrice && curAvgVol < prevAvgVol * 0.8    // 底背离
  };
}

// ========== 核心买入信号 ==========
function generateBuySignal(tickData) {
  const { code, name, prices, highs, lows, volumes } = tickData;
  if (prices.length < 25) return null;

  const curPrice = prices[prices.length - 1];

  // --- 1. 价格结构分析 ---
  // 把tick价格序列构造成简化candles
  const candles = prices.map((p, i) => ({
    close: p,
    high: highs ? highs[i] : p * 1.002,
    low: lows ? lows[i] : p * 0.998,
    time: i
  }));
  const structure = analyzePriceStructure(candles);

  // 必须有支撑位才允许买入
  if (!structure.nearestSupport) return null;

  // 当前价必须在支撑位附近
  if (!isNearSupport(curPrice, structure, SIGNAL_CONFIG.entry_support_threshold)) return null;

  // --- 2. 计算止损/止盈 ---
  const stopLoss = calcStopLoss(structure, SIGNAL_CONFIG.sl_buffer);
  const takeProfit = calcTakeProfit(structure, SIGNAL_CONFIG.tp_buffer);

  // 必须有压力位才能计算止盈,否则不入场
  if (!stopLoss || !takeProfit) return null;

  // --- 3. 验证盈亏比 ---
  const rr = validateRiskReward(curPrice, stopLoss, takeProfit, SIGNAL_CONFIG.min_rr);
  if (!rr.valid) return null;  // 盈亏比不足2:1,放弃

  // --- 4. 技术指标确认 ---
  const rsi = calcRSI(prices, SIGNAL_CONFIG.rsi_period);
  const maFast = calcMA(prices, SIGNAL_CONFIG.ma_fast);
  const maSlow = calcMA(prices, SIGNAL_CONFIG.ma_slow);
  const boll = calcBollinger(prices, 20);
  const diverg = detectVolumeDivergence(prices, volumes);

  if (!rsi || !maFast || !maSlow) return null;

  // 指标打分系统 (避免单一指标假信号)
  const indicators = {};
  let score = 0;

  // RSI超卖 (必要条件,没有RSI确认不买)
  indicators.rsiOversold = rsi < SIGNAL_CONFIG.rsi_oversold;
  if (!indicators.rsiOversold) return null;   // RSI不满足直接拒绝
  score += 2;  // RSI超卖权重2

  // 金叉有效 (+2分)
  indicators.validGoldenCross = isValidGoldenCross(prices, maFast, maSlow);
  if (indicators.validGoldenCross) score += 2;

  // 价格在布林下轨附近 (+1分)
  if (boll) {
    indicators.nearBollLower = curPrice <= boll.lower * 1.005;
    if (indicators.nearBollLower) score += 1;
  }

  // 底背离 (+2分,强信号)
  indicators.bottomDivergence = diverg.bottom;
  if (indicators.bottomDivergence) score += 2;

  // 支撑位测试次数越多越可靠 (+1~2分)
  const supportTests = structure.nearestSupport.tests;
  if (supportTests >= 3) score += 2;
  else if (supportTests >= 2) score += 1;

  // 分数不足3分不入场
  if (score < 3) return null;

  // --- 5. 组装信号 ---
  const reasons = [];
  if (indicators.rsiOversold) reasons.push(`RSI:${rsi.toFixed(0)}超卖`);
  if (indicators.validGoldenCross) reasons.push('有效金叉');
  if (indicators.nearBollLower) reasons.push('布林下轨');
  if (indicators.bottomDivergence) reasons.push('量价底背离');
  reasons.push(`支撑×${supportTests}`);

  return {
    type: 'buy',
    code,
    name: name || code,
    price: curPrice,
    tp: takeProfit,
    sl: stopLoss,
    score,
    reason: reasons.join(' | '),
    rrRatio: rr.ratio.toFixed(1),
    support: structure.nearestSupport.price,
    resistance: structure.nearestResistance?.price || null,
    structure,
    indicators
  };
}

// ========== 核心卖出信号 ==========
// 卖出逻辑: 到达压力位 OR 支撑破了止损 OR RSI超买+顶背离
function generateSellSignal(tickData, position) {
  if (!position) return null;
  const { prices, highs, lows, volumes } = tickData;
  if (prices.length < 10) return null;

  const curPrice = prices[prices.length - 1];

  // --- 硬性止损 (支撑破了必须止损,不管其他指标) ---
  if (curPrice <= position.sl) {
    return {
      type: 'sell',
      code: position.code,
      name: position.name,
      price: curPrice,
      reason: `⚠️ 止损触发 (跌破支撑 ${position.sl.toFixed(3)})`,
      pnl: (curPrice - position.cost) * position.shares,
      forced: true
    };
  }

  // --- 硬性止盈 (到达压力位) ---
  if (curPrice >= position.tp) {
    return {
      type: 'sell',
      code: position.code,
      name: position.name,
      price: curPrice,
      reason: `✅ 止盈触发 (到达压力 ${position.tp.toFixed(3)})`,
      pnl: (curPrice - position.cost) * position.shares,
      forced: true
    };
  }

  // --- 软性卖出信号 (技术指标 + 价格结构) ---
  const rsi = calcRSI(prices, SIGNAL_CONFIG.rsi_period);
  const maFast = calcMA(prices, SIGNAL_CONFIG.ma_fast);
  const maSlow = calcMA(prices, SIGNAL_CONFIG.ma_slow);
  const diverg = detectVolumeDivergence(prices, volumes);

  if (!rsi || !maFast || !maSlow) return null;

  const candles = prices.map((p, i) => ({
    close: p,
    high: highs ? highs[i] : p * 1.002,
    low: lows ? lows[i] : p * 0.998,
    time: i
  }));
  const structure = analyzePriceStructure(candles);

  let sellScore = 0;
  const sellReasons = [];

  // RSI超买
  if (rsi > SIGNAL_CONFIG.rsi_overbought) {
    sellScore += 2;
    sellReasons.push(`RSI:${rsi.toFixed(0)}超买`);
  }

  // 死叉 (快线下穿慢线 且 快线斜率向下)
  if (maFast < maSlow) {
    const slope = calcMASlope(prices, SIGNAL_CONFIG.ma_fast);
    if (slope && slope < -SIGNAL_CONFIG.ma_slope_min) {
      sellScore += 2;
      sellReasons.push('有效死叉');
    }
  }

  // 顶背离 (价格在压力位附近 + 量价背离)
  if (diverg.top) {
    sellScore += 2;
    sellReasons.push('量价顶背离');
  }

  // 接近压力位
  if (structure.nearestResistance && isNearResistance(curPrice, structure, SIGNAL_CONFIG.entry_resist_threshold)) {
    sellScore += 1;
    sellReasons.push(`接近压力${structure.nearestResistance.price.toFixed(3)}`);
  }

  // 有盈利才触发软性卖出
  const hasPnl = curPrice > position.cost * 1.005;
  if (sellScore >= 3 && hasPnl) {
    return {
      type: 'sell',
      code: position.code,
      name: position.name,
      price: curPrice,
      reason: sellReasons.join(' | '),
      pnl: (curPrice - position.cost) * position.shares,
      forced: false
    };
  }

  return null;
}

// ========== 模拟数据生成 (测试用) ==========
function generateMockCandles(code, bars = 60) {
  const basePrices = {
    '159915': 1.021, '513050': 0.892, '159949': 1.234,
    '512690': 1.456, '512480': 0.678, '515790': 2.134
  };
  const names = {
    '159915': '创业板ETF', '513050': '中概互联', '159949': '创业板50',
    '512690': '酒ETF', '512480': '半导体ETF', '515790': '光伏ETF'
  };

  const base = basePrices[code] || 1.0;
  const prices = [], highs = [], lows = [], volumes = [];

  // 构造一段有支撑压力结构的行情:
  // 先涨→遇阻回落→到支撑→反弹
  let price = base;
  for (let i = 0; i < bars; i++) {
    const phase = i / bars;
    let trend;
    if (phase < 0.3) trend = 0.002;          // 前30根 上涨
    else if (phase < 0.5) trend = -0.003;    // 中20根 回落
    else if (phase < 0.7) trend = -0.001;    // 下探支撑
    else trend = 0.002;                      // 后30根 反弹

    const noise = (Math.random() - 0.5) * 0.004;
    price = price * (1 + trend + noise);
    price = Math.max(price, base * 0.92);

    const high = price * (1 + Math.random() * 0.003);
    const low = price * (1 - Math.random() * 0.003);
    const vol = 100000 * (1 + Math.random());

    prices.push(price);
    highs.push(high);
    lows.push(low);
    volumes.push(vol);
  }

  return {
    code,
    name: names[code] || code,
    prices,
    highs,
    lows,
    volumes
  };
}

// ========== StrategyEngine 类 ==========
class StrategyEngine {
  constructor() {
    this.watchList = ['159915', '513050', '159949', '512690', '512480', '515790'];
    this.tickCache = {};  // { code: {name, prices[], highs[], lows[], volumes[]} }
  }

  updateTick(code, tick) {
    if (!this.tickCache[code]) {
      this.tickCache[code] = { code, name: tick.name || code, prices: [], highs: [], lows: [], volumes: [] };
    }
    const c = this.tickCache[code];
    c.prices.push(tick.price);
    c.highs.push(tick.high || tick.price * 1.002);
    c.lows.push(tick.low || tick.price * 0.998);
    c.volumes.push(tick.volume || 0);
    // 保留最近80根
    if (c.prices.length > 80) {
      ['prices','highs','lows','volumes'].forEach(k => c[k].shift());
    }
  }

  // 检查所有标的的信号
  checkAllSignals(currentPosition) {
    if (currentPosition) {
      const data = this.tickCache[currentPosition.code];
      if (data) {
        const sell = generateSellSignal(data, currentPosition);
        if (sell) return sell;
      }
    }
    for (const code of this.watchList) {
      const data = this.tickCache[code];
      if (data && data.prices.length >= 25) {
        const buy = generateBuySignal(data);
        if (buy) return buy;
      }
    }
    return null;
  }

  // 模拟测试信号
  simulateSignal() {
    const code = this.watchList[Math.floor(Math.random() * this.watchList.length)];
    const mock = generateMockCandles(code, 60);
    return generateBuySignal(mock);
  }
}

if (typeof window !== 'undefined') {
  window.StrategyEngine = StrategyEngine;
  window.generateBuySignal = generateBuySignal;
  window.generateSellSignal = generateSellSignal;
  window.generateMockCandles = generateMockCandles;
}
