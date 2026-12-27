// HA colors native icons as a whole. Use shape to distinguish the four endpoints.
const positions = ["top left", "top right", "bottom left", "bottom right"];
const keys = positions.map((_, i) =>
  `M${4 + i % 2 * 11} ${2 + Math.floor(i / 2) * 11}h5q2 0 2 2v5q0 2-2 2h-5q-2 0-2-2v-5q0-2 2-2Z`
);
const outlines = keys.map((key, i) =>
  `${key}M${4 + i % 2 * 11} ${4 + Math.floor(i / 2) * 11}v5h5v-5Z`
);
const icons = new Map(positions.map((_, i) => [
  `button-${i + 1}`, {
    path: keys[i],
    secondaryPath: outlines.filter((_, j) => i !== j).join(""),
  },
]));
window.customIcons ??= {};
window.customIcons.lgmatrix = {
  async getIcon(name) {
    return icons.get(name) ?? { path: keys.join("") };
  },
  async getIconList() {
    return [...icons.keys()].map((name, i) => ({name, keywords: ["matrix", positions[i]]}));
  },
};

const sharedStyles = `
  button {
    display: flex; align-items: center; min-width: 0; cursor: pointer;
    color: inherit; font: inherit; background: none; border: 0;
    padding: 0; text-align: start; min-height: 40px;
  }
  span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  svg { width: 40px; height: 40px; flex: none; }
  .key { fill: var(--matrix-key-color, #e2e5e8); }
  .missing { stroke: var(--error-color, #b3261e); stroke-width: 1.6; }
  .blink { animation: pulse 1s steps(1) infinite; }
  @keyframes pulse { 50% { opacity: 0; } }
  @media (prefers-reduced-motion: reduce) { .blink { animation: none; } }
`;

const liveIcon = `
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
        </svg>`;

class MatrixDisplay extends HTMLElement {
  constructor(markup) {
    super();
    const root = this.attachShadow({ mode: "open" });
    root.innerHTML = `<style>${sharedStyles}</style>${markup}`;
    this._name = root.querySelector(".name");
    this._icon = root.querySelector("svg");
    this._keys = [...root.querySelectorAll("g")];
    root.querySelector(".details").onclick = () => {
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
    const language = this._hass.language;
    if (this._last && this._last.room === room && this._last.language === language &&
        buttons.every((led, i) => led === this._last.buttons[i])) return;
    this._last = {room, buttons, language};
    this._name.textContent = room
      ? name ?? room.attributes.friendly_name ?? entity
      : `${entity} (not found)`;
    this._renderRoom(room);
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

class MatrixEntityRow extends MatrixDisplay {
  constructor() {
    super(`
      <style>
        :host { display: flex; align-items: center; min-height: 40px; gap: 8px; }
        button { gap: 16px; flex: 1; }
      </style>
      <button type="button" class="details">${liveIcon}<span class="name"></span></button>
      <ha-entity-toggle></ha-entity-toggle>`);
    this._toggle = this.shadowRoot.querySelector("ha-entity-toggle");
  }

  _renderRoom(room) {
    this._toggle.stateObj = room;
  }
}

class MatrixTile extends MatrixDisplay {
  static getStubConfig(hass) {
    const dimmer = Object.values(hass.states).find(s =>
      s.attributes.matrix_dimmer && hass.states[s.attributes.matrix_dimmer]);
    return { type: "custom:matrix-tile", entity: dimmer?.attributes.matrix_dimmer ?? "light.room_spots" };
  }

  static getConfigForm() {
    return {
      schema: [
        {
          name: "entity", required: true,
          selector: { entity: { filter: {
            domain: "light", integration: "fibaro",
            capabilities: { supported_color_modes: ["brightness"] },
          } } },
        },
        { name: "name", selector: { text: {} } },
      ],
      computeLabel: field => field.name === "entity" ? "Fibaro room dimmer" : "Name",
    };
  }

  getGridOptions() {
    return { columns: 6, rows: 2, min_columns: 6, min_rows: 2 };
  }

  getCardSize() {
    return 2;
  }

  constructor() {
    super(`
      <style>
        ha-card {
          display: grid; grid-template-columns: 40px minmax(0, 1fr);
          grid-template-rows: 1fr 42px; gap: 10px; padding: 11px;
          height: 100%; box-sizing: border-box;
        }
        .details { flex-direction: column; justify-content: center; align-items: stretch; }
        .name { font-size: var(--ha-font-size-m, 14px); font-weight: var(--ha-font-weight-medium, 500); }
        .state { font-size: var(--ha-font-size-s, 12px); }
        button:disabled, input:disabled { cursor: default; opacity: .55; }
        input {
          --accent: var(--state-light-active-color, var(--amber-color, #ffbf45));
          --track: color-mix(in srgb, currentColor 8%, transparent);
          appearance: none; grid-column: 1 / -1; width: 100%; min-width: 0;
          height: 42px; margin: 0; border-radius: 12px; cursor: pointer; color: inherit;
          background: linear-gradient(var(--direction, to right), var(--accent) var(--level), var(--track) var(--level));
        }
        input:dir(rtl) { --direction: to left; }
        input::-webkit-slider-thumb {
          appearance: none; background: var(--handle); border-radius: 3px; width: 4px; height: 22px;
        }
        input::-moz-range-thumb {
          background: var(--handle); border: 0; border-radius: 3px; width: 4px; height: 22px;
        }
        [role=alert] { grid-column: 1 / -1; color: var(--error-color, #b3261e); }
        [role=alert]:empty { display: none; }
      </style>
      <ha-card>
        <button type="button" class="power" role="switch">${liveIcon}</button>
        <button type="button" class="details">
          <span class="name"></span><span class="state"></span>
        </button>
        <input type="range" min="0" max="100" step="1">
        <div role="alert"></div>
      </ha-card>`);
    const root = this.shadowRoot;
    this._power = root.querySelector(".power");
    this._state = root.querySelector(".state");
    this._slider = root.querySelector("input");
    this._error = root.querySelector("[role=alert]");
    this._power.onclick = () => this._call("toggle");
    this._slider.oninput = () => {
      this._adjusting = true;
      this._level(this._slider.valueAsNumber);
    };
    this._slider.onchange = () => {
      this._adjusting = false;
      const level = this._slider.valueAsNumber;
      if (level === 0) this._call("turn_off");
      else this._call("turn_on", { brightness_pct: level });
    };
    this._slider.onpointercancel = () => {
      this._adjusting = false;
      this._renderRoom(this._hass.states[this._config.entity]);
    };
  }

  async _call(service, data = {}) {
    const entity = this._config.entity;
    this._error.textContent = "";
    try {
      await this._hass.callService("light", service, { entity_id: entity, ...data });
    } catch (error) {
      this._error.textContent = error.message || String(error);
      this._renderRoom(this._hass.states[this._config.entity]);
    }
  }

  _level(level) {
    this._slider.value = level;
    this._slider.style.setProperty("--level", `${level}%`);
    this._slider.style.setProperty("--handle", level ? "#0008" : "transparent");
    this._slider.setAttribute("aria-valuetext", `${level}%`);
  }

  _renderRoom(room) {
    const on = room?.state === "on";
    const available = (on || room?.state === "off") && !room.attributes.matrix_button;
    this._power.disabled = this._slider.disabled = !available;
    if (!available) this._adjusting = false;
    this._power.setAttribute("aria-checked", String(on));
    this._power.setAttribute("aria-label", this._name.textContent);
    this._slider.setAttribute("aria-label",
      `${this._name.textContent} ${this._hass.localize?.("ui.card.light.brightness") || "Brightness"}`);
    const state = room ? this._hass.formatEntityState(room) : "";
    const level = on ? Math.max(1, Math.round((room.attributes.brightness ?? 255) * 100 / 255)) : 0;
    this._state.textContent = on ? `${state} · ${level}%` : state;
    if (!this._adjusting || !available) this._level(level);
  }
}

if (!customElements.get("matrix-entity-row")) {
  customElements.define("matrix-entity-row", MatrixEntityRow);
}
if (!customElements.get("matrix-tile")) {
  customElements.define("matrix-tile", MatrixTile);
  window.customCards ??= [];
  window.customCards.push({
    type: "matrix-tile",
    name: "Matrix Tile",
    description: "Live Logic Group backlights and a Fibaro room dimmer.",
    preview: true,
    getEntitySuggestion(hass, entityId) {
      if (!entityId.startsWith("light.")) return null;
      const dimmer = hass.states[entityId]?.attributes.matrix_dimmer ??
        Object.values(hass.states).find(s => s.attributes.matrix_dimmer === entityId)?.attributes.matrix_dimmer;
      return dimmer ? { config: { type: "custom:matrix-tile", entity: dimmer } } : null;
    },
  });
}
