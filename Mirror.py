#!/usr/bin/python3
# -*- coding: utf-8 -*-
# vim:ts=4:expandtab
# (c) Jerzy Kędra 2013-2019

""" Mirror.py : Mirror a podcast to local resource.

    This script is intended to be run daily from cron,
    and copies incoming podcasts into a local directory.
    Primarily designed to mirror Daily Audio Bible podcasts,
    after I have got caught with missing podcasts at end of
    the year, when Brian Hardin (the podcast's author) removed the old
    podcasts and started a new yearly cycle.
    Default config: mirror.cfg
    Config properties:

    TODO: limit max nr of podcasts downloaded in one pass.
"""

import os
import sys

#
import argparse
import logging
import configparser
from DAB import DABItem
from Podcast import Podcast
import datetime
#
# import mp3


def initLog(log, args, logfile=None):
    """Initialize logging system

    :params log: logger object
    :params args: argsparse.parse_args()
    :params logfile: optional log file path
    """
    log_levels = {0: logging.WARNING,
                  1: logging.INFO,
                  2: logging.DEBUG}

    verbosity = min(args.verbose or 0, 2)
    log.setLevel(log_levels[verbosity])

    if logfile:
        chnLog = logging.FileHandler(os.path.abspath(logfile), mode='a')
        chnLog.setFormatter(
            logging.Formatter("%(asctime)s [%(levelname)s]: %(message)s"))
        log.addHandler(chnLog)

    if not args.silent:
        chnStr = logging.StreamHandler()
        chnStr.setFormatter(logging.Formatter("%(levelname)s:%(message)s"))
        log.addHandler(chnStr)


def initParser():
    """
    https://docs.python.org/3/howto/argparse.html
    https://docs.python.org/3/library/argparse.html#module-argparse

    Returns argparse.Namespace object.
    """
    p = argparse.ArgumentParser()
    p.add_argument("-v", "--verbose", action="count",
                   help="increases verbosity")
    p.add_argument("-d", "--days", type=int, default=30,
                   help="how far in the past go")
    p.add_argument("-t", "--target", default=None,
                   help="target data directory (overrides config)")
    p.add_argument("-l", "--logfile",
                   help="logging to file, log file path required")
    p.add_argument("-s", "--silent", action="store_true",
                   help="silent mode - suppress terminal output")
    return p.parse_args()


def mirror_podcasts(baseurl, args, log):
    for pi in Podcast(baseurl, DABItem):
        now = (
            datetime.datetime.now(pi.date.tzinfo)
            if pi.date.tzinfo is not None
            else datetime.datetime.now()
        )
        podcast_age = now - pi.date
        if podcast_age > datetime.timedelta(days=args.days):
            log.debug(f"{pi.name} {pi.date} too old")
            continue

        # can you ever download the file, reiterate if not
        try:
            pi.getsize()
        except (IOError, TypeError) as e:
            log.warning(f"Failed to get size for {pi.name}: {e}")
            continue

        verbose = bool(args.verbose and args.verbose > 1 and not args.silent)
        pi.download_description()
        pi.download(verbose)


def main():
    args = initParser()
    config = configparser.ConfigParser()
    cf = config.read(['mirror.cfg', os.path.expanduser('~/.mirror.cfg')])
    if not cf:
        print("config file not found", file=sys.stderr)
        sys.exit(1)

    logfile = args.logfile or config.get("Mirror", "log", fallback=None)
    if logfile:
        logfile = os.path.expanduser(logfile)

    log = logging.getLogger(__name__)
    initLog(log, args, logfile=logfile)
    log.debug("config file %s" % str(cf))

    baseurl = config.get("RSS", "baseurl")
    target_dir = (
        args.target
        or config.get("Mirror", "data", fallback=None)
        or "DATA"
    )
    target_dir = os.path.expanduser(target_dir)

    if not os.path.isdir(target_dir):
        os.makedirs(target_dir)
    log.debug(f"changing dir to {target_dir}")
    os.chdir(target_dir)

    try:
        mirror_podcasts(baseurl, args, log)
    except KeyboardInterrupt:
        log.info("Interrupted by user")
        if not args.silent:
            print("\nInterrupted by user", file=sys.stderr)
        sys.exit(130)


if __name__ == "__main__":
    main()
