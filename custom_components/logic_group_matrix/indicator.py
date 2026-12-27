"""Per-button color selection, independent of the HA and Fibaro transports."""

from dataclasses import asdict, dataclass, replace
from typing import Any

from .matrix import OFF, RGB, Color, parse_color

ACTIVE = 32
PASSIVE = 64
MODES = {"direct": 0, "active": ACTIVE, "passive": PASSIVE}


@dataclass(frozen=True)
class Override:
    # None is reserved for the short-lived light effect, not a user key.
    key: str | None
    color: Color
    priority: int
    expires: float | None


@dataclass(frozen=True)
class Indicator:
    base: Color = OFF
    active: RGB | None = None
    passive: RGB | None = None
    pending: int = 0
    overrides: tuple[Override, ...] = ()

    @property
    def winner(self) -> Override | None:
        return max(reversed(self.overrides), key=lambda item: item.priority, default=None)

    @property
    def visible(self) -> Color:
        return top.color if (top := self.winner) else self.base

    def clear(self, key: str | None) -> "Indicator":
        return replace(self, overrides=tuple(o for o in self.overrides if o.key != key))

    def put(self, item: Override) -> "Indicator":
        return replace(self, overrides=(*self.clear(item.key).overrides, item))

    def expire(self, now: float) -> "Indicator":
        return replace(self, overrides=tuple(
            o for o in self.overrides if o.expires is None or o.expires > now
        ))

    def set_color(self, rgb: RGB, mode: int) -> "Indicator":
        if mode == ACTIVE:
            if self.active == rgb:
                return self
            return replace(self, active=rgb, pending=self.pending | ACTIVE)
        base = (*rgb, mode)
        if mode == PASSIVE and (self.passive != rgb or self.base != base):
            return replace(self, base=base, passive=rgb, pending=self.pending | PASSIVE)
        return replace(self, base=base)

    def commands(self, previous: "Indicator") -> list[Color]:
        """Defer slot writes while a temporary color owns the display."""
        if self.overrides:
            return [self.visible] if self.visible != previous.visible else []
        commands: list[Color] = []
        if self.pending & ACTIVE and self.active is not None:
            commands.append((*self.active, ACTIVE))
        if self.pending & PASSIVE and self.passive is not None:
            commands.append((*self.passive, PASSIVE))
        # A passive write alone selects the idle color. End a direct override
        # explicitly, including when an active or passive slot was updated.
        if previous.overrides:
            commands.append((*self.base[:3], 0) if self.base[3] == PASSIVE else self.base)
        elif self.base != previous.base and not self.pending & PASSIVE:
            commands.append(self.base)
        return commands

    def snapshot(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def restore(cls, data: dict[str, Any]) -> "Indicator":
        def color(channels: list[int]) -> Color:
            return parse_color(",".join(map(str, channels)))

        def slot(name: str) -> RGB | None:
            values = data[name]
            return None if values is None else color([*values, 0])[:3]

        return cls(
            base=color(data["base"]),
            active=slot("active"),
            passive=slot("passive"),
            pending=int(data["pending"]),
            overrides=tuple(
                Override(
                    o["key"], color(o["color"]), int(o["priority"]),
                    None if o["expires"] is None else float(o["expires"]),
                )
                for o in data["overrides"]
            ),
        )
