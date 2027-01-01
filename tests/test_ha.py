from unittest.mock import patch

import pytest
from homeassistant import config_entries, loader
from homeassistant.core import HomeAssistant
from homeassistant.helpers import (
    device_registry,
    entity,
    entity_registry,
    frame,
    translation,
)

from custom_components.shanghai_water import api, config_flow
from custom_components.shanghai_water.coordinator import DOMAIN

from .test_api import session


@pytest.fixture
async def hass(tmp_path):
    instance = HomeAssistant(str(tmp_path))
    instance.config.skip_pip = True
    instance.config_entries = config_entries.ConfigEntries(instance, {})
    loader.async_setup(instance)

    for helper in (frame, entity, translation, device_registry):
        helper.async_setup(instance)
    await instance.config_entries.async_initialize()
    await device_registry.async_load(instance, load_empty=True)
    await entity_registry.async_load(instance, load_empty=True)

    with (
        patch.object(config_flow, "async_get_clientsession", return_value=session(200)),
        patch(
            "custom_components.shanghai_water.async_get_clientsession",
            return_value=session(200),
        ),
    ):
        yield instance
    await instance.async_block_till_done()
    await instance.async_stop(force=True)


async def submit(hass, account="000", confirmed=True):
    flow = hass.config_entries.flow
    form = await flow.async_init(DOMAIN, context={"source": "user"})
    assert form["step_id"] == "user"
    return await flow.async_configure(
        form["flow_id"], {"account": account, "confirmed": confirmed}
    )


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (api.NoBills, "no_bills"),
        (api.Unauthorized, "invalid_auth"),
        (api.Temporary, "cannot_connect"),
        (api.BillError, "invalid_response"),
    ],
)
async def test_reject(hass, error, reason):
    with patch.object(api.Client, "fetch", side_effect=error):
        assert (await submit(hass))["errors"] == {"base": reason}
    assert not hass.config_entries.async_entries(DOMAIN)


async def test_input(hass):
    assert (await submit(hass, "fake"))["errors"] == {"account": "invalid_account"}
    assert (await submit(hass, confirmed=False))["errors"] == {"base": "ownership"}


async def test_lifecycle(hass):
    result = await submit(hass)
    entry = result["result"]
    await hass.async_block_till_done()
    assert entry.state == config_entries.ConfigEntryState.LOADED
    assert (await submit(hass, " 000 "))["reason"] == "already_configured"
    assert (await submit(hass, "001"))["result"].entry_id != entry.entry_id
    await hass.async_block_till_done()
    assert len(hass.states.async_all("sensor")) == 24
    coordinator = entry.runtime_data
    assert coordinator.update_interval.total_seconds() == 86400
    synced = coordinator.synced
    with patch.object(api.Client, "fetch", side_effect=api.Temporary):
        await coordinator.async_refresh()
    assert coordinator.synced == synced
    assert (
        sum(state.state == "unavailable" for state in hass.states.async_all("sensor"))
        == 12
    )
    await coordinator.async_refresh()
    assert all(
        state.state != "unavailable" for state in hass.states.async_all("sensor")
    )
    options = hass.config_entries.options
    form = await options.async_init(entry.entry_id)
    await options.async_configure(form["flow_id"], {"hours": 48})
    await hass.async_block_till_done()
    assert entry.runtime_data.update_interval.total_seconds() == 172800
    for item in hass.config_entries.async_entries(DOMAIN):
        assert await hass.config_entries.async_unload(item.entry_id)


async def test_reauth(hass):
    entry = (await submit(hass))["result"]
    await hass.async_block_till_done()
    flow = hass.config_entries.flow
    form = await flow.async_init(
        DOMAIN,
        context={
            "source": "reauth",
            "entry_id": entry.entry_id,
            "unique_id": entry.unique_id,
        },
        data=entry.data,
    )
    assert form["step_id"] == "reauth_confirm"
    with patch.object(api.Client, "fetch", side_effect=api.Unauthorized):
        assert (await flow.async_configure(form["flow_id"], {}))["errors"] == {
            "base": "invalid_auth"
        }
    assert (await flow.async_configure(form["flow_id"], {}))[
        "reason"
    ] == "reauth_successful"
    await hass.async_block_till_done()
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_states(hass):
    entry = (await submit(hass))["result"]
    await hass.async_block_till_done()
    sensors = hass.states.async_all("sensor")
    volumes = [s for s in sensors if s.attributes.get("device_class") == "water"]
    assert len(volumes) == 4
    (energy,) = [s for s in volumes if s.attributes.get("state_class") == "total"]
    assert energy.state == "unknown"
    volumes.remove(energy)
    assert sorted(float(s.state) for s in volumes) == [3, 8.5, 8.5]
    assert all(
        s.attributes["unit_of_measurement"] == "m³"
        and "state_class" not in s.attributes
        for s in volumes
    )
    assert sum(s.attributes.get("unit_of_measurement") == "CNY" for s in sensors) == 3
    bills = next(s.attributes["bills"] for s in sensors if s.state == "2027-01")
    assert bills[0]["usage"] == "8.50" and bills[1]["total"] is None
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_energy_setup_and_reload(hass):
    from .test_energy import A, B, C

    def data(*rows):
        return tuple(
            api.Bill(
                **row,
                sewage=None,
                water_fee=None,
                sewage_fee=None,
                total=None,
                next_date=None,
                status=None,
            )
            for row in rows
        )

    with patch.object(api.Client, "fetch", return_value=data(B, A)):
        entry = (await submit(hass))["result"]
        await hass.async_block_till_done()
        (meter,) = [
            s
            for s in hass.states.async_all("sensor")
            if s.attributes.get("state_class") == "total"
        ]
        assert float(meter.state) == 50 and meter.attributes["device_class"] == "water"
        assert (
            meter.attributes["unit_of_measurement"] == "m³"
            and "last_reset" not in meter.attributes
        )
    with patch.object(api.Client, "fetch", return_value=data(C, B, A)):
        await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        assert float(hass.states.get(meter.entity_id).state) == 53.5
    with patch.object(api.Client, "fetch", return_value=data(B, A)):
        await entry.runtime_data.async_refresh()
        assert hass.states.get(meter.entity_id).state == "unknown"
    assert await hass.config_entries.async_unload(entry.entry_id)
