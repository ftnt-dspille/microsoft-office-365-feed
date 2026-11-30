"""Shared plumbing for the data-ingestion setup and the live ingestion proof.

Environment (read at run time, never printed):
  PYFSR_INSTANCE  pyfsr instance alias of the FortiSOAR box (required)
  LIVE_CONFIG     connector configuration name (default: the box default configuration)

The feed is public and anonymous: there are no credentials to load.
"""
from __future__ import annotations

import os
import sys
import warnings

CONNECTOR = "microsoft-office-365-feed-v2"
LABEL = "Microsoft Office 365 Feed (v2)"  # the Source value the Fetch and Create workflow writes
MACRO_STEM = "MicrosoftOffice365FeedV2LastPullTime_"  # the Ingest workflow's pullTimeMacro prefix


def client():
    from pyfsr.instances import InstanceRegistry

    alias = os.environ.get("PYFSR_INSTANCE")
    if not alias:
        sys.exit("set PYFSR_INSTANCE to the box alias")
    warnings.filterwarnings("ignore")
    c = InstanceRegistry.load().client(alias)
    c.timeout = 240
    return c


def config_name() -> str:
    """LIVE_CONFIG if set, else the box's default configuration for the connector."""
    name = os.environ.get("LIVE_CONFIG")
    if name:
        return name
    d = client().connectors.default_config(CONNECTOR)
    resolved = (d.get("name") if isinstance(d, dict) else getattr(d, "name", None)) if d else None
    return resolved or "Office 365 Feed Lab v2"
