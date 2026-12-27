// Home Assistant Entities card row. The toggle belongs only to the room light.
class MatrixEntityRow extends HTMLElement {
  constructor() {
    super();
    const root = this.attachShadow({ mode: "open" });
    root.innerHTML = `
      <style>
        :host { display: flex; align-items: center; min-height: 40px; gap: 8px; }
        button {
          display: flex; align-items: center; gap: 16px; flex: 1; min-width: 0;
          cursor: pointer; color: inherit; font: inherit; background: none;
          border: 0; padding: 0; text-align: start; min-height: 40px;
        }
        span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
        svg { width: 40px; height: 40px; flex: none; }
        .key { fill: var(--matrix-key-color, #e2e5e8); }
        .missing { stroke: var(--error-color, #b3261e); stroke-width: 1.6; }
        .blink { animation: pulse 1s steps(1) infinite; }
        @keyframes pulse { 50% { opacity: 0; } }
        @media (prefers-reduced-motion: reduce) { .blink { animation: none; } }
      </style>
      <button type="button">
        <svg viewBox="0 0 40 40" role="img">
          <defs>
            <linearGradient id="plate" x2="0" y2="1">
              <stop stop-color="#fff"/><stop offset="1" stop-color="#c4c9ce"/>
            </linearGradient>
            <linearGradient id="shine" x2=".3" y2="1">
              <stop stop-color="#fff" stop-opacity=".42"/>
              <stop offset=".55" stop-color="#fff" stop-opacity=".03"/>
              <stop offset="1" stop-color="#242935" stop-opacity=".12"/>
            </linearGradient>
          </defs>
          <rect x="2" y="3" width="36" height="35" rx="4" fill="#000" opacity=".16"/>
          <rect x="2" y="2" width="36" height="35" rx="4" fill="url(#plate)" stroke="#999fa6" stroke-width=".65"/>
          <rect x="4.5" y="4.5" width="31" height="30" rx="2" fill="#858c93"/>
          ${[0, 1, 2, 3].map(i => `
            <g transform="translate(${5 + (i % 2) * 15.5} ${5 + Math.floor(i / 2) * 15})">
              <rect class="key" width="14.5" height="14" rx="1.3"/>
              <rect class="led" width="14.5" height="14" rx="1.3" opacity="0"/>
              <rect width="14.5" height="14" rx="1.3" fill="url(#shine)"/>
              <path d="M4 10 L10 4"/>
            </g>`).join("")}
        </svg>
        <span></span>
      </button>
      <ha-entity-toggle></ha-entity-toggle>`;
    this._toggle = root.querySelector("ha-entity-toggle");
    this._name = root.querySelector("span");
    this._icon = root.querySelector("svg");
    this._keys = [...root.querySelectorAll("g")];
    root.querySelector("button").onclick = () => {
      this.dispatchEvent(new CustomEvent("hass-more-info", {
        bubbles: true, composed: true, detail: { entityId: this._config.entity },
      }));
    };
  }

  setConfig(config) {
    if (!/^light\.[a-z0-9_]+$/.test(config.entity)) {
      throw new Error("Set entity to the Fibaro room light, not a button.");
    }
    const order = config.order ?? [1, 2, 3, 4];
    if (!Array.isArray(order) || order.length !== 4 ||
        ![1, 2, 3, 4].every(n => order.includes(n))) {
      throw new Error("order must contain button numbers 1, 2, 3 and 4 once each.");
    }
    this._config = { ...config, order };
    this._ids = null;
    this._last = null;
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    this._render();
  }

  _render() {
    if (!this._hass || !this._config) return;
    const { states } = this._hass;
    const { entity, name, order } = this._config;
    const room = states[entity];
    if (!this._ids || !this._ids.every((id, i) =>
      states[id]?.attributes.matrix_dimmer === entity &&
      states[id].attributes.matrix_button === order[i])) {
      const buttons = new Map();
      for (const state of Object.values(states)) {
        if (state.attributes.matrix_dimmer === entity) {
          buttons.set(state.attributes.matrix_button, state.entity_id);
        }
      }
      this._ids = order.map(n => buttons.get(n));
    }
    const buttons = this._ids.map(id => states[id]);
    if (this._last && this._last.room === room &&
        buttons.every((led, i) => led === this._last.buttons[i])) return;
    this._last = {room, buttons};
    this._toggle.stateObj = room;
    this._name.textContent = room
      ? name ?? room.attributes.friendly_name ?? entity
      : `${entity} (not found)`;
    const labels = buttons.map((led, i) => {
      const { rgb_color: rgb, brightness, effect, matrix_interval } = led?.attributes ?? {};
      const lit = led?.state === "on" && Array.isArray(rgb) && rgb.length === 3 &&
        Number.isFinite(brightness);
      const key = this._keys[i];
      const surface = key.querySelector(".led");
      surface.setAttribute("fill", lit ? `rgb(${rgb.join(",")})` : "none");
      surface.setAttribute("opacity", lit ? Math.sqrt(brightness / 255) : 0);
      surface.classList.toggle("blink", lit && effect === "Blink");
      surface.style.animationDuration = `${Math.max(1, 2 * (matrix_interval ?? 0.5))}s`;
      key.querySelector("path").classList.toggle("missing", !lit && led?.state !== "off");
      const status = lit
        ? `RGB ${rgb.join(", ")} at ${Math.round(brightness / 2.55)}%${effect === "Blink" ? ", blinking" : ""}`
        : led?.state === "off" ? "off" : "unavailable";
      return `${order[i]}: ${status}`;
    });
    this._icon.setAttribute("aria-label", `Matrix ${labels.join("; ")}`);
    this._icon.parentElement.title = labels.join("\n");
  }
}

if (!customElements.get("matrix-entity-row")) {
  customElements.define("matrix-entity-row", MatrixEntityRow);
}
