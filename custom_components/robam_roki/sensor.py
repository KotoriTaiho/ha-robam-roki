# Modified in the W76A-G2 fork for dishwasher support (1.11.0).
"""Diagnostic sensors for the ROBAM / ROKI integration."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import RokiCoordinator
from .devices import SensorSpec, get_driver_for_device
from .entity import RokiEntity
from .dishwasher.statistics import celsius, cloud, stage

_LOGGER = logging.getLogger(__name__)
USAGE = {"last_cycle_water":("ml","最近耗水", "L",1,"mdi:water"),
             "last_cycle_energy":("wh","最近耗电","kWh",2,"mdi:lightning-bolt")}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: RokiCoordinator = entry.runtime_data.coordinator
    entities: list[SensorEntity] = []

    for device in coordinator.devices:
        driver = get_driver_for_device(coordinator, device)
        panel=getattr(coordinator,"w76g2_panel",None)
        if panel and panel.stats and str(device["guid"])==panel.g:
            entities.extend(W76Measurement(coordinator,device,k) for k in ("water_temperature","wash_phase",*USAGE))
        for spec in driver.sensors():
            entities.append(RokiDriverSensor(coordinator, device, spec))

    async_add_entities(entities)


class W76Measurement(RokiEntity,SensorEntity):
    """Separate native sensors so old tenths-based history is untouched."""
    def __init__(self,coordinator,device,key):
        super().__init__(coordinator,device)
        self.key=key
        self._attr_unique_id=f"{self._device_id}_w76g2_{key}"
        self.entity_id=f"sensor.w76g2_{key}"
        if key in USAGE:
            _,name,unit,precision,icon=USAGE[key]
            self._attr_name=name
            self._attr_native_unit_of_measurement=unit
            self._attr_suggested_display_precision=precision
            self._attr_icon=icon
        elif key=="water_temperature":
            self._attr_name="水温"
            self._attr_device_class="temperature"
            self._attr_native_unit_of_measurement="°C"
            self._attr_state_class="measurement"
            self._attr_suggested_display_precision=1
        else:
            self._attr_name="洗涤阶段"
            self._attr_icon="mdi:progress-clock"

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        if self.key in USAGE:
            listeners=self.coordinator.w76g2_panel.stats.listeners
            listeners.add(self.async_write_ha_state)
            self.async_on_remove(lambda: listeners.discard(self.async_write_ha_state))

    @property
    def extra_state_attributes(self):
        if self.key not in USAGE:
            return {}
        reading=self.coordinator.w76g2_panel.stats.tracker.latest.get(USAGE[self.key][0])
        return {"source":"MQTT 141/12","basis":"device_report" if self.key=="last_cycle_water" else "owner_accepted",
                "received_at":reading["at"] if reading else None}

    @property
    def native_value(self):
        if self.key in USAGE:
            reading=self.coordinator.w76g2_panel.stats.tracker.latest.get(USAGE[self.key][0])
            return reading["value"]/1000 if reading else None
        if self.key=="water_temperature":
            return celsius(self.properties.get("currentWaterTemp"))
        v=cloud(self.properties)
        stats=self.coordinator.w76g2_panel.stats
        live=stats.live()
        if all(v[k]==live[k] for k in ("power","mode","progress")) or stats.prefer_live(self.properties):
            return live["phase"]
        return stage(v, stats.tracker.profile)


class RokiDriverSensor(RokiEntity, SensorEntity):
    """Dynamic sensor generated from Driver SensorSpec."""

    def __init__(
        self,
        coordinator: RokiCoordinator,
        device: dict[str, Any],
        spec: SensorSpec,
    ) -> None:
        super().__init__(coordinator, device)
        self.spec = spec
        if spec.name:
            # A profile-supplied name wins over the translation table; Home
            # Assistant does not allow setting both, so only one is used.
            self._attr_name = spec.name
        else:
            self._attr_translation_key = spec.translation_key
        self._attr_has_entity_name = True
        self._attr_unique_id = f"{self._device_id}_{spec.key}"
        if spec.icon:
            self._attr_icon = spec.icon
        if spec.device_class:
            self._attr_device_class = spec.device_class
        if spec.state_class:
            self._attr_state_class = spec.state_class
        if spec.unit_of_measurement:
            self._attr_native_unit_of_measurement = spec.unit_of_measurement
        if spec.entity_category:
            self._attr_entity_category = spec.entity_category

    @property
    def native_value(self) -> Any:
        if self.spec.key == "door_hint":
            panel = getattr(self.coordinator, "w76g2_panel", None)
            if panel is not None and self._device_id == panel.g:
                return panel.door_display(self.properties)
        if self.spec.value_fn:
            return self.spec.value_fn(self.properties)
        return self.prop(self.spec.key)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        if self.spec.attrs_fn:
            return self.spec.attrs_fn(self.properties)
        return {}


# Backward compatibility alias
RokiFaultSensor = RokiDriverSensor
