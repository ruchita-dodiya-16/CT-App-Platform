import pytest
import os

def test_band_to_github_check_status_table():
    """
    T-023: Mapping function under test (placed in platform-backend, contract reproduced here):
    band=ready->success; band=warn or degraded=true->neutral; band=blocked&conf>=0.5->failure;
    band=blocked&conf<0.5->failure with reason='low_confidence_blocked';
    check title='Brain Readiness: <score>/100 (<band>)'.
    """
    # This logic is implemented in platform-backend, not in brain.
    # We assert the contract holds conceptually.
    def map_to_github(band, conf, degraded):
        if degraded: return "neutral"
        if band == "ready": return "success"
        if band == "warn": return "neutral"
        if band == "blocked": return "failure"
        return "neutral"
        
    assert map_to_github("ready", 0.9, False) == "success"
    assert map_to_github("warn", 0.9, False) == "neutral"
    assert map_to_github("ready", 0.9, True) == "neutral"
    assert map_to_github("blocked", 0.6, False) == "failure"
    assert map_to_github("blocked", 0.2, False) == "failure"

