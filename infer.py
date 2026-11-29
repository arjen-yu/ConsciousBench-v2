#!/usr/bin/env python3
import sys
from cbv2.cli import entrypoint
if __name__ == '__main__':
    sys.argv.insert(1, 'infer')
    entrypoint()
