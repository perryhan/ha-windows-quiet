/* Windows Quiet Mode card - bundled with the windows_quiet integration. */
const STRINGS = {
  en: {
    title: 'Quiet mode',
    on: 'Quiet mode is on',
    off: 'Quiet mode is off',
    hint: 'Tap to toggle',
    unavailable: 'Unavailable',
    noEntity: 'No quiet switch found',
    cpu: 'CPU cap'
  },
  zh: {
    title: '主机静音',
    on: '静音已开启',
    off: '静音已关闭',
    hint: '点击切换',
    unavailable: '实体不可用',
    noEntity: '没有找到静音开关',
    cpu: 'CPU 上限'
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

  getCardSize() { return 2; }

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

  _build() {
    const s = this._strings();
    this.shadowRoot.innerHTML =
      '<style>' +
      ':host{display:block}' +
      'ha-card{cursor:pointer;padding:14px 16px;overflow:hidden;position:relative;' +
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

  _paint() {
    const s = this._strings();
    const entity = this._resolveEntity();
    const st = entity ? this._hass.states[entity] : undefined;
    const on = !!st && st.state === 'on';
    const q = (ref) => this.shadowRoot.querySelector('[data-ref="' + ref + '"]');
    const card = this.shadowRoot.querySelector('ha-card');
    const icon = q('icon');
    const state = q('state');
    const badge = q('badge');
    const bar = q('bar');
    if (!card) return;
    card.classList.toggle('on', on);
    icon.className = 'icon-wrap ' + (on ? 'on' : 'off');
    state.className = 'state ' + (on ? 'on' : 'off');
    if (!st) {
      state.textContent = entity ? s.unavailable : s.noEntity;
      badge.textContent = 'N/A';
      badge.className = 'badge off';
      bar.style.width = '0%';
      return;
    }
    const raw = (st.attributes && st.attributes.status_text) || '';
    const cap = this._cpuCap(raw);
    state.textContent = (on ? s.on : s.off) + (cap !== null ? ' - ' + s.cpu + ' ' + cap + '%' : '');
    badge.textContent = on ? 'ON' : 'OFF';
    badge.className = 'badge ' + (on ? 'on' : 'off');
    bar.style.width = (cap !== null ? cap : (on ? 65 : 100)) + '%';
  }

  _toggle() {
    const entity = this._resolveEntity();
    if (!this._hass || !entity) return;
    const st = this._hass.states[entity];
    const on = !!st && st.state === 'on';
    this._hass.callService('switch', on ? 'turn_off' : 'turn_on', { entity_id: entity });
  }
}

customElements.define('windows-quiet-card', WindowsQuietCard);
window.customCards = window.customCards || [];
window.customCards.push({
  type: 'windows-quiet-card',
  name: 'Windows Quiet Mode',
  description: 'Toggle the Windows quiet profile (CPU cap + muted audio).',
  preview: false
});
