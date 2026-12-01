"""Shared entity base for the Tesla BLE integration."""

from __future__ import annotations

from typing import Any

from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .manager import INFOTAINMENT_STATES, RECENT_MAX_AGE, TeslaBLEManager


def async_add_supported_entities(
    manager: TeslaBLEManager,
    async_add_entities: AddEntitiesCallback,
    entities: list[tuple[Entity, tuple[str, ...]]],
) -> None:
    def add_observed() -> None:
        ready = [(entity, fields) for entity, fields in entities if manager.capabilities.intersection(fields)]
        if ready:
            registry = er.async_get(manager.hass)
            for entity, _ in ready:
                domain = entity.unique_id.split("_", 2)[1]
                entity_id = registry.async_get_entity_id(domain, DOMAIN, entity.unique_id)
                if entity_id and registry.async_get(entity_id).disabled_by == er.RegistryEntryDisabler.INTEGRATION:
                    registry.async_update_entity(entity_id, disabled_by=None)
            async_add_entities([entity for entity, _ in ready])
            for item in ready:
                entities.remove(item)

    manager.entry.async_on_unload(manager.async_add_listener(add_observed))
    add_observed()


class TeslaBLEEntity(Entity):
    """Base entity bound to a TeslaBLEManager."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, manager: TeslaBLEManager, key: str, state: str | None = None) -> None:
        self.manager = manager
        self._state_key = state
        self._attr_unique_id = f"{manager.vin}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, manager.vin)},
            name=manager.device_name,
            manufacturer="Tesla",
            model="Vehicle",
            connections={("bluetooth", manager.address)},
        )

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self.manager.async_add_listener(self.async_write_ha_state))

    # How long a reading stays visible once the car stops answering:
    #   "persistent": the last reading, until replaced (odometer, battery, ...)
    #   "recent": up to RECENT_MAX_AGE after the reading (power, temperatures, ...)
    #   "live": only while the vehicle status is fresh (the car answers now)
    _freshness = "persistent"
    # Controls are usable while the car is in Bluetooth range; a command then
    # connects or fails with an error instead of being dropped silently by HA.
    _control = False

    @property
    def available(self) -> bool:
        manager = self.manager
        if not self._state_key:
            return not manager._stopped
        if self._control:
            return manager.control_available(self._state_key)
        if self._freshness == "live":
            return manager.state_available(self._state_key)
        return manager.reading_available(self._state_key, RECENT_MAX_AGE if self._freshness == "recent" else None)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Expose whether this group's last reading is older than its freshness window."""
        if self._state_key not in INFOTAINMENT_STATES:
            return None
        return {"stale": not self.manager.state_fresh(self._state_key)}
