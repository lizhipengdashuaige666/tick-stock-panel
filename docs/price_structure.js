// ========== 价格结构分析模块 ==========
// 识别前高前低，建立支撑压力体系
// 所有策略信号都必须基于价格结构，不允许在"空中"触发

// ========== 核心概念 ==========
// SwingHigh: 摆动高点 — 左右各N根K线都比它低
// SwingLow:  摆动低点 — 左右各N根K线都比它高
// Support:   支撑位 — 多次测试未破的前低
// Resistance:压力位 — 多次测试未破的前高

const STRUCTURE_CONFIG = {
  swingLookback: 3,       // 判断摆动高低点的左右各N根K线
  minSwings: 2,           // 有效支撑/压力至少需要测试N次
  levelTolerance: 0.003,  // 价格相差0.3%以内视为同一价格区域
  maxLevels: 5,           // 最多保留N个有效支撑/压力位
  confirmCandles: 1       // 收盘在支撑位上方N根才算守住支撑
};

// ========== 识别摆动高低点 ==========
function findSwingPoints(candles) {
  // candles: [{open, high, low, close, time}, ...]
  if (candles.length < STRUCTURE_CONFIG.swingLookback * 2 + 1) return { highs: [], lows: [] };

  const N = STRUCTURE_CONFIG.swingLookback;
  const swingHighs = [];
  const swingLows = [];

  for (let i = N; i < candles.length - N; i++) {
    const current = candles[i];

    // 判断是否是摆动高点
    let isSwingHigh = true;
    for (let j = i - N; j <= i + N; j++) {
      if (j === i) continue;
      if (candles[j].high >= current.high) {
        isSwingHigh = false;
        break;
      }
    }
    if (isSwingHigh) {
      swingHighs.push({ price: current.high, index: i, time: current.time });
    }

    // 判断是否是摆动低点
    let isSwingLow = true;
    for (let j = i - N; j <= i + N; j++) {
      if (j === i) continue;
      if (candles[j].low <= current.low) {
        isSwingLow = false;
        break;
      }
    }
    if (isSwingLow) {
      swingLows.push({ price: current.low, index: i, time: current.time });
    }
  }

  return { highs: swingHighs, lows: swingLows };
}

// ========== 聚合成支撑/压力位 ==========
// 把相近价格的摆动点合并为一个价格区域
function clusterLevels(swingPoints, type) {
  const tol = STRUCTURE_CONFIG.levelTolerance;
  const clusters = [];

  for (const pt of swingPoints) {
    // 找是否有已有cluster价格接近
    let found = false;
    for (const cluster of clusters) {
      if (Math.abs(pt.price - cluster.price) / cluster.price <= tol) {
        // 合并：价格取平均，测试次数+1
        cluster.price = (cluster.price * cluster.tests + pt.price) / (cluster.tests + 1);
        cluster.tests++;
        cluster.lastIndex = Math.max(cluster.lastIndex, pt.index);
        found = true;
        break;
      }
    }
    if (!found) {
      clusters.push({
        price: pt.price,
        tests: 1,
        type,
        lastIndex: pt.index,
        firstIndex: pt.index
      });
    }
  }

  // 按测试次数降序，只保留最强的N个
  return clusters
    .filter(c => c.tests >= 1)
    .sort((a, b) => b.tests - a.tests)
    .slice(0, STRUCTURE_CONFIG.maxLevels);
}

// ========== 主分析函数 ==========
function analyzePriceStructure(candles) {
  const { highs, lows } = findSwingPoints(candles);

  const supports = clusterLevels(lows, 'support');
  const resistances = clusterLevels(highs, 'resistance');

  const currentPrice = candles[candles.length - 1].close;

  // 找当前价格下方最近的支撑位
  const nearestSupport = supports
    .filter(s => s.price < currentPrice)
    .sort((a, b) => b.price - a.price)[0] || null;

  // 找当前价格上方最近的压力位
  const nearestResistance = resistances
    .filter(r => r.price > currentPrice)
    .sort((a, b) => a.price - b.price)[0] || null;

  // 计算到支撑/压力位的距离
  const distToSupport = nearestSupport
    ? (currentPrice - nearestSupport.price) / currentPrice
    : null;
  const distToResistance = nearestResistance
    ? (nearestResistance.price - currentPrice) / currentPrice
    : null;

  return {
    currentPrice,
    supports,
    resistances,
    nearestSupport,
    nearestResistance,
    distToSupport,     // 到最近支撑的距离比例
    distToResistance,  // 到最近压力的距离比例
    riskRewardRatio: (distToSupport && distToResistance)
      ? distToResistance / distToSupport
      : null
  };
}

// ========== 判断是否在支撑区间附近 ==========
function isNearSupport(currentPrice, structure, threshold = 0.008) {
  // 阈值0.8%: 当前价在支撑位上方0.8%以内视为"接近支撑"
  if (!structure.nearestSupport) return false;
  const dist = (currentPrice - structure.nearestSupport.price) / currentPrice;
  return dist >= 0 && dist <= threshold;
}

// ========== 判断是否在压力区间附近 ==========
function isNearResistance(currentPrice, structure, threshold = 0.008) {
  if (!structure.nearestResistance) return false;
  const dist = (structure.nearestResistance.price - currentPrice) / currentPrice;
  return dist >= 0 && dist <= threshold;
}

// ========== 计算真实止损位 ==========
// 止损 = 最近支撑位下方 tolerance%（支撑破了说明判断错误）
function calcStopLoss(structure, slBuffer = 0.003) {
  if (!structure.nearestSupport) return null;
  return structure.nearestSupport.price * (1 - slBuffer);
}

// ========== 计算真实止盈位 ==========
// 止盈 = 下一个压力位下方 tolerance%
function calcTakeProfit(structure, tpBuffer = 0.003) {
  if (!structure.nearestResistance) return null;
  return structure.nearestResistance.price * (1 - tpBuffer);
}

// ========== 验证盈亏比 ==========
function validateRiskReward(entryPrice, stopLoss, takeProfit, minRatio = 2.0) {
  if (!stopLoss || !takeProfit) return { valid: false, ratio: null };
  const risk = entryPrice - stopLoss;
  const reward = takeProfit - entryPrice;
  if (risk <= 0 || reward <= 0) return { valid: false, ratio: null };
  const ratio = reward / risk;
  return { valid: ratio >= minRatio, ratio };
}

// ========== 生成K线图标注数据 ==========
// 供图表库使用（ECharts/LightweightCharts）
function generateChartAnnotations(structure) {
  const lines = [];

  for (const sup of structure.supports) {
    lines.push({
      type: 'support',
      price: sup.price,
      tests: sup.tests,
      color: '#3fb950',       // 绿色支撑线
      style: sup.tests >= 2 ? 'solid' : 'dashed',
      label: `支撑 ${sup.price.toFixed(3)} (×${sup.tests})`
    });
  }

  for (const res of structure.resistances) {
    lines.push({
      type: 'resistance',
      price: res.price,
      tests: res.tests,
      color: '#f85149',       // 红色压力线
      style: res.tests >= 2 ? 'solid' : 'dashed',
      label: `压力 ${res.price.toFixed(3)} (×${res.tests})`
    });
  }

  return lines;
}

// 导出
if (typeof window !== 'undefined') {
  window.analyzePriceStructure = analyzePriceStructure;
  window.isNearSupport = isNearSupport;
  window.isNearResistance = isNearResistance;
  window.calcStopLoss = calcStopLoss;
  window.calcTakeProfit = calcTakeProfit;
  window.validateRiskReward = validateRiskReward;
  window.generateChartAnnotations = generateChartAnnotations;
  window.findSwingPoints = findSwingPoints;
}
