"""Probe explicitly enabled local hardware and print only capability receipts."""
import json
import os
from pathlib import Path
import tempfile
from check import APP, ROOT, run


def main():
    with tempfile.TemporaryDirectory(prefix="overwatch-native-") as temp:
        env = dict(os.environ, OVERWATCH_STATE=str(Path(temp) / "state"))
        run(env, ROOT / "scripts/build-native")
        expected = {"wifi": "signal", "bluetooth": "advertisements", "network": "interfaces_up"}
        for module in expected:
            run(env, APP, "module", module, "enable", "15")
        uuid = "00000000-0000-4000-8000-000000000085"
        run(env, APP, "bluetooth-register", "native-fixture", "Native non-match fixture", "other", uuid)
        run(env, APP, "collect", "once")
        rows = json.loads(run(env, APP, "observations"))
        status = json.loads(run(env, APP, "status"))
        metrics = {module: sorted(row["metric"] for row in rows if row["module"] == module)
                   for module in expected}
        health = {row["id"]: row["health"] for row in status["modules"]}
        for module, required in expected.items():
            assert required in metrics[module], (module, health[module])
            assert health[module] == "ready", (module, health[module])
        wi_fi = json.loads(run(env, APP, "wifi", "local", "local", "workstation"))
        assert len(wi_fi["samples"]) == 1, wi_fi
        reading = wi_fi["samples"][0]
        assert reading["signal"] < 0
        assert len({row["ts"] for row in rows if row["module"] == "wifi"}) == 1
        if "noise" in metrics["wifi"] and reading["signal"] >= reading["noise"]:
            assert reading["snr_db"] == reading["signal"] - reading["noise"]
        if "channel_band" in metrics["wifi"]:
            assert reading["band"] in (2, 5, 6)
        equipment = json.loads(run(env, APP, "bluetooth-history", "native-fixture"))["observations"]
        assert [(row["metric"], row["value"]) for row in equipment] == [("ble_seen", 0)]
        assert uuid not in run(env, APP, "bluetooth-equipment")
        connection = json.loads(run(env, APP, "bluetooth-connection", "native-fixture"))
        assert connection == {"status": "ready", "connection": "peripheral-not-known"}
        signal = json.loads(run(env, APP, "bluetooth-signal", "native-fixture"))
        assert signal == {"schema": "overwatch.bluetooth-signal/v1", "status": "not-detected", "sample": None}
        assert json.loads(run(env, APP, "observations")) == rows
        assert json.loads(run(env, APP, "verify"))["verified"] == len(rows)
        receipt = {"live_metrics": metrics, "wifi_band_ghz": reading["band"], "health": health,
                   "bluetooth_connection": connection, "bluetooth_signal": signal, "radio": json.loads(run(env, APP, "radio"))}
        print(json.dumps(receipt))


if __name__ == "__main__":
    main()
