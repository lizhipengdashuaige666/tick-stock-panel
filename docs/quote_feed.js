// ========== 实时行情接入(腾讯行情接口,script标签跨域拉取) ==========
// 用法: <script src="quote_feed.js"></script>
// 每 POLL_INTERVAL 毫秒轮询一次,通过 window.onQuote(code, quote) 回调

const QUOTE_CONFIG = {
  symbols: ['sh159915', 'sh513050', 'sz159949', 'sh512690', 'sh512480', 'sh515790'],
  pollInterval: 3000, // 3秒轮询
  apiBase: 'https://qt.gtimg.cn/q='
};

// 腾讯行情字段(以 ~ 分隔):
// [1]名称 [2]代码 [3]最新价 [4]昨收 [5]今开 [6]成交量(手)
// [31]涨跌 [32]涨跌% [33]最高 [34]最低 ... [44]时间戳
function parseTencentQuote(raw, code) {
  try {
    const fields = raw.split('~');
    if (fields.length < 40) return null;

    const price = parseFloat(fields[3]);
    const prevClose = parseFloat(fields[4]);
    const open = parseFloat(fields[5]);
    const high = parseFloat(fields[33]);
    const low = parseFloat(fields[34]);
    const changePct = parseFloat(fields[32]);

    if (!isFinite(price) || price <= 0) return null;

    return {
      code: code.replace(/^(sh|sz)/, ''),
      name: fields[1],
      price,
      prevClose,
      open,
      high,
      low,
      changePct
    };
  } catch (err) {
    console.error('解析行情失败:', code, err);
    return null;
  }
}

// 通过动态 script 标签拉取(规避CORS,腾讯接口返回 v_sh159915="..." 形式)
function fetchQuotes(onAllQuotes) {
  const url = QUOTE_CONFIG.apiBase + QUOTE_CONFIG.symbols.join(',');

  const script = document.createElement('script');
  script.src = url + '&_=' + Date.now(); // 防缓存

  script.onerror = () => {
    console.error('行情拉取失败(网络错误)');
    if (typeof onFeedError === 'function') onFeedError('网络错误');
    cleanup();
  };

  function cleanup() {
    if (script.parentNode) script.parentNode.removeChild(script);
    delete window.__quoteFetchDone;
  }

  window.__quoteFetchDone = () => {
    const quotes = [];
    for (const sym of QUOTE_CONFIG.symbols) {
      const varName = 'v_' + sym;
      const raw = window[varName];
      if (raw) {
        const q = parseTencentQuote(raw, sym);
        if (q) quotes.push(q);
        delete window[varName];
      }
    }
    if (quotes.length > 0) {
      onAllQuotes(quotes);
    } else if (typeof onFeedError === 'function') {
      onFeedError('无有效数据');
    }
    cleanup();
  };

  // 腾讯接口直接返回赋值语句,加载完即可读取
  script.onload = () => {
    // 赋值语句执行完毕后变量已在 window 上
    setTimeout(window.__quoteFetchDone, 0);
  };

  document.head.appendChild(script);
}

// ========== 行情轮询管理器 ==========
class QuoteFeed {
  constructor(onQuotes, onError) {
    this.onQuotes = onQuotes;
    this.onError = onError || (msg => console.error('行情错误:', msg));
    this.running = false;
    this.timer = null;
    this.lastQuotes = {};
    this.failCount = 0;
  }

  start() {
    if (this.running) return;
    this.running = true;
    console.log('🚀 实时行情已启动,轮询间隔:', QUOTE_CONFIG.pollInterval / 1000, '秒');
    this._poll();
    this.timer = setInterval(() => this._poll(), QUOTE_CONFIG.pollInterval);
  }

  stop() {
    this.running = false;
    if (this.timer) clearInterval(this.timer);
    console.log('⏹️ 实时行情已停止');
  }

  _poll() {
    fetchQuotes((quotes) => {
      this.failCount = 0;
      for (const q of quotes) {
        this.lastQuotes[q.code] = q;
      }
      if (typeof this.onQuotes === 'function') this.onQuotes(quotes);
    });

    // 拉取失败不会触发onerror以外的情况,静默计数
  }

  getLastQuote(code) {
    return this.lastQuotes[code] || null;
  }
}

// 判断当前是否交易时间(A股:9:30-11:30, 13:00-15:00, 周一至周五)
function isTradingTime(date = new Date()) {
  const day = date.getDay();
  if (day === 0 || day === 6) return false; // 周末

  const hm = date.getHours() * 100 + date.getMinutes();
  return (hm >= 930 && hm <= 1130) || (hm >= 1300 && hm <= 1500);
}

// 导出
if (typeof window !== 'undefined') {
  window.QuoteFeed = QuoteFeed;
  window.isTradingTime = isTradingTime;
  window.QUOTE_SYMBOLS = QUOTE_CONFIG.symbols;
}
