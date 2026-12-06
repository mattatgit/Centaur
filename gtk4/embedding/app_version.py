"""Centaur's public release number and its protocol-1 build identity."""
import os
from pathlib import Path
import re


RELEASE = Path(__file__).with_name('release-version').read_text().strip()
NUMBER = r'(?:0|[1-9][0-9]*)'
BUILD = re.compile(rf'({NUMBER}\.{NUMBER}\.{NUMBER})(?:-preview)?\+(?:[0-9a-f]{{7,40}}(?:-dirty)?|dev)')


def running_build():
    return RELEASE + '+' + os.environ.get('CENTAUR_GTK4_BUILD_ID', 'dev')


def release_number(version):
    match = BUILD.fullmatch(version.removeprefix('Centaur GTK4 '))
    if not match:
        raise ValueError('Invalid Centaur release version.')
    return match[1]


def release_order(version):
    return (*map(int, release_number(version).split('.')), '-preview+' not in version)


def release_label(version):
    return 'V' + release_number(version)
