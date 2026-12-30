"""Configuration loading: defaults, then a YAML file, then environment variables."""

from __future__ import annotations

import copy
import os
from pathlib import Path
from typing import Any

import yaml

DEFAULTS: dict[str, Any] = {
    "box_id": "ayonsaphi-box-001",
    # "simulation" runs without hardware; "hardware" drives real interfaces.
    "mode": "simulation",
    "data_dir": "./data",
    "failover": {
        "fiber_interface": "eth0",
        "cellular_interface": "wwan0",
        "probe_hosts": ["1.1.1.1", "8.8.8.8", "9.9.9.9"],
        "probe_timeout_s": 1.5,
        "check_interval_s": 2.0,
        # Consecutive failed checks before switching to cellular.
        "fail_threshold": 3,
        # Consecutive good checks on fiber before switching back.
        "recover_threshold": 5,
        "fiber_metric": 100,
        "cellular_metric": 600,
    },
    "modem": {
        "serial_port": "/dev/ttyUSB2",
        "baudrate": 115200,
        "gps_enabled": True,
    },
    "telemetry": {
        "state_interval_s": 300,
        "offline_queue_max": 5000,
    },
    "cloud": {
        # "none", "local" (Mosquitto), "mqtt" (generic TLS broker, e.g. AWS IoT)
        # or "huawei_iotda".
        "backend": "local",
        "host": "localhost",
        "port": 1883,
        "tls": False,
        "ca_cert": None,
        "client_cert": None,
        "client_key": None,
        "username": None,
        "password": None,
        "topic_prefix": "ayonsaphi",
        # Huawei IoTDA specific
        "device_id": None,
        "device_secret": None,
        "service_id": "AyonsaPhiBox",
    },
    "domotics": {
        "broker_host": "localhost",
        "broker_port": 1883,
        "topic_prefix": "ayonsaphi/home",
        "relays": {"salon": 1, "chambre": 2, "cuisine": 3, "exterieur": 4},
    },
    "assistant": {
        "language": "fr",
        # OpenAI-compatible endpoint (Huawei MaaS, DeepSeek...). Empty = offline rules only.
        "llm_base_url": "",
        "llm_api_key": "",
        "llm_model": "deepseek-v3",
        "llm_timeout_s": 8,
    },
}

ENV_MAP = {
    "AYONSAPHI_BOX_ID": ("box_id",),
    "AYONSAPHI_MODE": ("mode",),
    "AYONSAPHI_CLOUD_BACKEND": ("cloud", "backend"),
    "AYONSAPHI_CLOUD_HOST": ("cloud", "host"),
    "AYONSAPHI_CLOUD_PORT": ("cloud", "port"),
    "AYONSAPHI_IOTDA_DEVICE_ID": ("cloud", "device_id"),
    "AYONSAPHI_IOTDA_SECRET": ("cloud", "device_secret"),
    "AYONSAPHI_LLM_BASE_URL": ("assistant", "llm_base_url"),
    "AYONSAPHI_LLM_API_KEY": ("assistant", "llm_api_key"),
    "AYONSAPHI_LLM_MODEL": ("assistant", "llm_model"),
}


def _merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


def load_config(path: str | os.PathLike | None = None) -> dict[str, Any]:
    cfg = copy.deepcopy(DEFAULTS)
    if path and Path(path).exists():
        with open(path, encoding="utf-8") as fh:
            cfg = _merge(cfg, yaml.safe_load(fh) or {})
    for env, keys in ENV_MAP.items():
        if env in os.environ:
            node = cfg
            for k in keys[:-1]:
                node = node[k]
            value: Any = os.environ[env]
            if keys[-1] == "port":
                value = int(value)
            node[keys[-1]] = value
    Path(cfg["data_dir"]).mkdir(parents=True, exist_ok=True)
    return cfg
