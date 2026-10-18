"""Coordinator for Bluetti integration."""

from __future__ import annotations
import asyncio
from datetime import timedelta
import logging
from homeassistant.components import bluetooth
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from bluetti_bt_lib import build_device, DeviceReader, DeviceReaderConfig

from .const import BACKOFF_SECONDS, KEEP_ALIVE_SECONDS
from .utils import mac_loggable
from .types import FullDeviceConfig


class PollingCoordinator(DataUpdateCoordinator):
    """Polling coordinator."""

    def __init__(
        self,
        hass: HomeAssistant,
        config: FullDeviceConfig,
        lock: asyncio.Lock,
    ):
        """Initialize coordinator."""
        super().__init__(
            hass,
            logging.getLogger(
                f"{__name__}.{mac_loggable(config.address).replace(':', '_')}"
            ),
            name="Bluetti polling coordinator",
            update_interval=timedelta(seconds=config.polling_interval),
        )

        self.config = config
        self.reader = None
        self.failures = 0
        self.absent = False

        # Create client
        self.logger.info("Creating client for %s", config.name)
        bluetti_device = build_device(config.name)

        if bluetti_device is None:
            self.logger.error("Device is unknown type: %s", config.name)
            return

        keep_alive = (
            max(KEEP_ALIVE_SECONDS, config.polling_interval * 1.5)
            if KEEP_ALIVE_SECONDS > 0
            else 0
        )

        self.reader = DeviceReader(
            config.address,
            bluetti_device,
            self.hass.loop.create_future,
            DeviceReaderConfig(
                config.polling_timeout,
                config.use_encryption,
                keep_alive,
            ),
            lock,
        )

    async def _async_update_data(self):
        """Fetch data from API endpoint.

        This is the place to pre-process the data to lookup tables
        so entities can quickly look up their data.
        """

        # Check if device is connected. Returns None like a failed read (the entities count those
        # and go unavailable); setting last_update_success here made the base class log
        # "recovered" on every poll. Logged once when the device goes away and once when it is back.
        if (
            bluetooth.async_address_present(
                self.hass, self.config.address, connectable=True
            )
            is False
        ):
            if not self.absent:
                self.logger.warning("Device not connected (no scanner sees it)")
                self.absent = True
            return None

        if self.absent:
            self.logger.info("Device seen again")
            self.absent = False

        if self.reader is None:
            self.logger.error(
                "Reader not initialized - device type may be unsupported: %s",
                self.config.name,
            )
            return None

        data = await self.reader.read()
        self._back_off(data is None)
        return data

    def _back_off(self, failed: bool):
        """Stretch the poll interval after failed reads in a row, reset it after a good one."""
        self.failures = self.failures + 1 if failed else 0
        seconds = self.config.polling_interval
        if self.failures >= 2:
            seconds = max(
                seconds, BACKOFF_SECONDS[min(self.failures - 2, len(BACKOFF_SECONDS) - 1)]
            )
        interval = timedelta(seconds=seconds)
        if interval != self.update_interval:
            if failed:
                self.logger.info(
                    "%d failed reads in a row, next read in %d s", self.failures, seconds
                )
            else:
                self.logger.info("Read succeeded, back to every %d s", seconds)
            self.update_interval = interval
