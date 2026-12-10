"""Automated SPY put-credit-spread trader for Questrade.

Paper mode by default. Nothing in this package reaches the market unless the
config sets ``mode = "live"`` *and* the confirmation environment variable is set
*and* the kill switch is off. See README.md.
"""
__version__ = "0.1.0"
