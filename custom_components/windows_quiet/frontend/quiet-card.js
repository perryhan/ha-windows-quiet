/* Windows Quiet Mode card v5 - bundled with the windows_quiet integration.
 * Shows the quiet switch plus the latest bridge metrics (CPU, memory, volume, fan).
 * Metrics arrive as attributes on the switch entity (coordinator refresh, default 30 s).
 */
const STRINGS = {
  en: {
    title: 'Quiet mode',
    on: 'Quiet mode is on',
    off: 'Quiet mode is off',
    hint: 'Tap to toggle',
    onHint: 'When you return to the PC you get a reminder; quiet stays on',
    unavailable: 'Unavailable',
    noEntity: 'No quiet switch found',
    cpu: 'CPU usage',
    cap: 'CPU cap',
    memory: 'Memory',
    volume: 'Volume',
    fan: 'Fan speed',
    muted: 'Muted',
    unmuted: 'Not muted',
    fanUnavailable: 'No reading',
    noData: 'No data'
  },
  zh: {
    title: '主机静音',
    on: '静音已开启',
    off: '静音已关闭',
    hint: '点击切换',
    onHint: '回到电脑时会提醒你；静音保持开启，不会自动解除',
    unavailable: '实体不可用',
    noEntity: '没有找到静音开关',
    cpu: 'CPU 使用率',
    cap: 'CPU 上限',
    memory: '内存',
    volume: '音量',
    fan: '风扇转速',
    muted: '已静音',
    unmuted: '未静音',
    fanUnavailable: '暂无读数',
    noData: '暂无数据'
  }
};

class WindowsQuietCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: 'open' });
    this._built = false;
  }

  static getStubConfig() {
    return { entity: '' };
  }

  setConfig(config) {
    this.config = config || {};
    this.entity = this.config.entity || '';
    this._built = false;
  }

  set hass(hass) {
    this._hass = hass;
    if (!this._built) { this._build(); this._built = true; }
    this._paint();
  }

  getCardSize() { return 3; }

  _strings() {
    const lang = (this._hass && this._hass.language) || 'en';
    return lang.toLowerCase().indexOf('zh') === 0 ? STRINGS.zh : STRINGS.en;
  }

  _resolveEntity() {
    if (this.entity) return this.entity;
    const states = (this._hass && this._hass.states) || {};
    for (const id of Object.keys(states)) {
      if (id.indexOf('switch.') !== 0) continue;
      const st = states[id];
      if (st && st.attributes && typeof st.attributes.status_text === 'string') return id;
    }
    return '';
  }

  _tile(key, icon, label) {
    return '<div class="metric" data-ref="tile-' + key + '">' +
      '<div class="m-head"><ha-icon icon="' + icon + '" data-ref="' + key + '-icon"></ha-icon><span>' + label + '</span></div>' +
      '<div class="m-value" data-ref="' + key + '-value">—</div>' +
      '<div class="m-sub" data-ref="' + key + '-sub"></div>' +
      '<div class="mini" data-ref="' + key + '-mini"><i data-ref="' + key + '-fill"></i></div>' +
      '</div>';
  }

  _build() {
    const s = this._strings();
    this.shadowRoot.innerHTML =
      '<style>' +
      ':host{display:block}' +
      'ha-card{cursor:pointer;padding:14px 16px 16px;overflow:hidden;position:relative;' +
      'border-radius:var(--ha-card-border-radius,12px);background:var(--ha-card-background,var(--card-background-color));' +
      'box-shadow:var(--ha-card-box-shadow,none);border:var(--ha-card-border-width,1px) solid var(--ha-card-border-color,var(--divider-color));' +
      'transition:transform .12s ease,box-shadow .2s ease}' +
      'ha-card:active{transform:scale(.985)}ha-card:hover{box-shadow:0 4px 14px rgba(0,0,0,.14)}' +
      '.glow{position:absolute;inset:0;opacity:0;transition:opacity .4s ease;' +
      'background:radial-gradient(120% 120% at 0% 0%,rgba(46,125,50,.16),transparent 60%)}' +
      'ha-card.on .glow{opacity:1}' +
      '.row{display:flex;align-items:center;gap:14px;position:relative}' +
      '.icon-wrap{width:48px;height:48px;border-radius:50%;display:flex;align-items:center;justify-content:center;' +
      'flex:0 0 auto;transition:background .35s ease,color .35s ease}' +
      '.icon-wrap ha-icon{--mdc-icon-size:26px;display:block}' +
      '.icon-wrap.on{background:rgba(46,125,50,.14);color:#2e7d32}' +
      '.icon-wrap.off{background:rgba(120,120,120,.14);color:#8a8a8a}' +
      '.icon-wrap.on ha-icon{animation:spin 2.6s linear infinite}' +
      '@keyframes spin{to{transform:rotate(360deg)}}' +
      '.info{flex:1 1 auto;min-width:0}' +
      '.title{font-size:15px;font-weight:600;line-height:1.2;color:var(--primary-text-color)}' +
      '.state{font-size:13px;margin-top:3px;font-weight:500}' +
      '.state.on{color:#2e7d32}.state.off{color:var(--secondary-text-color)}' +
      '.sub{font-size:11px;margin-top:2px;color:var(--secondary-text-color)}' +
      '.badge{flex:0 0 auto;padding:5px 11px;border-radius:999px;font-size:11px;font-weight:700;letter-spacing:.08em}' +
      '.badge.on{background:#2e7d32;color:#fff}.badge.off{background:rgba(120,120,120,.25);color:var(--secondary-text-color)}' +
      '.metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(104px,1fr));gap:8px;margin-top:14px;position:relative}' +
      '.metric{background:var(--secondary-background-color,rgba(127,127,127,.08));border-radius:10px;padding:8px 10px 9px;min-width:0}' +
      '.m-head{display:flex;align-items:center;gap:5px;font-size:11px;line-height:1.2;color:var(--secondary-text-color);white-space:nowrap;overflow:hidden}' +
      '.m-head ha-icon{--mdc-icon-size:14px;display:block;flex:0 0 auto}' +
      '.m-value{font-size:20px;font-weight:600;line-height:1.3;margin-top:3px;color:var(--primary-text-color);font-variant-numeric:tabular-nums;white-space:nowrap}' +
      '.m-sub{font-size:10.5px;line-height:1.35;color:var(--secondary-text-color);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;min-height:14px}' +
      '.m-sub.warn{color:var(--warning-color,#ffa000);font-weight:600}' +
      '.mini{height:3px;border-radius:2px;background:var(--divider-color);opacity:.6;margin-top:5px;overflow:hidden}' +
      '.mini>i{display:block;height:100%;width:0%;border-radius:2px;background:var(--primary-color,#03a9f4);transition:width .45s ease}' +
      '.bar{position:absolute;left:0;right:0;bottom:0;height:2px;background:var(--divider-color);opacity:.5}' +
      '.bar>i{display:block;height:100%;width:0%;background:#2e7d32;transition:width .45s ease}' +
      '</style>' +
      '<ha-card>' +
      '<div class="glow"></div>' +
      '<div class="row">' +
      '<div class="icon-wrap off" data-ref="icon"><ha-icon icon="mdi:fan"></ha-icon></div>' +
      '<div class="info">' +
      '<div class="title" data-ref="title">' + this._escape(this.config.name || s.title) + '</div>' +
      '<div class="state off" data-ref="state">-</div>' +
      '<div class="sub" data-ref="sub">' + s.hint + '</div>' +
      '</div>' +
      '<div class="badge off" data-ref="badge">--</div>' +
      '</div>' +
      '<div class="metrics">' +
      this._tile('cpu', 'mdi:cpu-64-bit', s.cpu) +
      this._tile('memory', 'mdi:memory', s.memory) +
      this._tile('volume', 'mdi:volume-high', s.volume) +
      this._tile('fan', 'mdi:fan', s.fan) +
      '</div>' +
      '<div class="bar"><i data-ref="bar"></i></div>' +
      '</ha-card>';
    const self = this;
    this.shadowRoot.querySelector('ha-card').addEventListener('click', function () { self._toggle(); });
  }

  _escape(value) {
    return String(value).replace(/[&<>]/g, function (c) {
      return c === '&' ? '&amp;' : (c === '<' ? '&lt;' : '&gt;');
    });
  }

  _cpuCap(text) {
    const m = /MAX[^0-9]*AC=(\d+)/i.exec(text || '');
    return m ? parseInt(m[1], 10) : null;
  }

  _num(v) {
    return (typeof v === 'number' && isFinite(v)) ? v : null;
  }

  _paint() {
    const s = this._strings();
    const entity = this._resolveEntity();
    const st = entity ? this._hass.states[entity] : undefined;
    const q = (ref) => this.shadowRoot.querySelector('[data-ref="' + ref + '"]');
    const card = this.shadowRoot.querySelector('ha-card');
    if (!card) return;
    const icon = q('icon');
    const state = q('state');
    const badge = q('badge');
    const bar = q('bar');
    const sub = q('sub');

    const attrs = (st && st.attributes) || {};
    const available = !!st && st.state !== 'unavailable' && st.state !== 'unknown';
    const on = !!st && st.state === 'on';
    card.classList.toggle('on', on);
    card.classList.remove('paused');
    icon.className = 'icon-wrap ' + (on ? 'on' : 'off');
    state.className = 'state ' + (available ? (on ? 'on' : 'off') : 'off');
    sub.textContent = s.hint;

    const cpu = this._num(attrs.cpu_percent);
    const mem = this._num(attrs.memory_percent);
    const vol = this._num(attrs.volume_percent);
    const rpm = this._num(attrs.fan_rpm);
    const capAttr = this._num(attrs.cpu_cap_percent);
    const limit = capAttr !== null ? capAttr : this._cpuCap(attrs.status_text || '');
    const muted = attrs.audio_muted === true;
    const memUsed = this._num(attrs.memory_used_mb);
    const memTotal = this._num(attrs.memory_total_mb);

    if (!st) {
      state.textContent = entity ? s.unavailable : s.noEntity;
      state.className = 'state off';
      badge.textContent = 'N/A';
      badge.className = 'badge off';
    } else if (!available) {
      state.textContent = s.unavailable;
      badge.textContent = 'N/A';
      badge.className = 'badge off';
    } else {
      state.textContent = (on ? s.on : s.off) + (limit !== null ? ' · ' + s.cap + ' ' + Math.round(limit) + '%' : '');
      badge.textContent = on ? 'ON' : 'OFF';
      badge.className = 'badge ' + (on ? 'on' : 'off');
      if (available && on) sub.textContent = s.onHint;
    }

    const setBar = (name, pct) => {
      const el = q(name + '-fill');
      if (el) el.style.width = (pct === null ? 0 : Math.max(0, Math.min(100, pct))) + '%';
    };

    q('cpu-value').textContent = cpu !== null ? cpu.toFixed(1) + '%' : '—';
    q('cpu-sub').textContent = limit !== null ? s.cap + ' ' + Math.round(limit) + '%' : s.noData;
    setBar('cpu', cpu);
    const cpuFill = q('cpu-fill');
    if (cpuFill) cpuFill.style.background = (cpu !== null && cpu >= 85) ? '#e53935' : ((cpu !== null && cpu >= 60) ? '#fb8c00' : '');

    q('memory-value').textContent = mem !== null ? mem.toFixed(1) + '%' : '—';
    if (mem !== null && memUsed !== null && memTotal !== null) {
      q('memory-sub').textContent = (memUsed / 1024).toFixed(1) + ' / ' + (memTotal / 1024).toFixed(0) + ' GB';
    } else {
      q('memory-sub').textContent = mem !== null ? s.memory : s.noData;
    }
    setBar('memory', mem);

    q('volume-value').textContent = vol !== null ? Math.round(vol) + '%' : '—';
    const volSub = q('volume-sub');
    if (attrs.audio_muted === true) {
      volSub.textContent = s.muted;
      volSub.className = 'm-sub warn';
    } else if (attrs.audio_muted === false) {
      volSub.textContent = s.unmuted;
      volSub.className = 'm-sub';
    } else {
      volSub.textContent = s.noData;
      volSub.className = 'm-sub';
    }
    const volIcon = q('volume-icon');
    if (volIcon) volIcon.setAttribute('icon', muted ? 'mdi:volume-off' : 'mdi:volume-high');
    const volTile = q('tile-volume');
    if (volTile) volTile.classList.toggle('muted', muted);
    setBar('volume', vol);

    q('fan-value').textContent = rpm !== null ? Math.round(rpm) + ' RPM' : '—';
    q('fan-sub').textContent = rpm !== null ? '' : s.fanUnavailable;
    const fanMini = q('fan-mini');
    if (fanMini) fanMini.style.display = 'none';

    bar.style.width = (limit !== null ? Math.max(0, Math.min(100, limit)) : (on ? 65 : 100)) + '%';
  }

  _toggle() {
    const entity = this._resolveEntity();
    if (!this._hass || !entity) return;
    const st = this._hass.states[entity];
    if (st && (st.state === 'unavailable' || st.state === 'unknown')) return;
    const on = !!st && st.state === 'on';
    this._hass.callService('switch', on ? 'turn_off' : 'turn_on', { entity_id: entity });
  }
}

customElements.define('windows-quiet-card', WindowsQuietCard);
window.customCards = window.customCards || [];
window.customCards.push({
  type: 'windows-quiet-card',
  name: 'Windows Quiet Mode',
  description: 'Toggle the Windows quiet profile and view CPU, memory, volume and fan data.',
  preview: false
});
