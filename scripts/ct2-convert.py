#!/usr/bin/env python3
"""ct2-transformers-converter, without needing the whole model in memory (same arguments, same output bytes).

The converter scales each weight in place. The weights are memory-mapped from the downloaded files, so that turns
every page it touches into memory of its own, which is not given back until the end: MADLAD 7B then needs its 33 GB
as well as the 8 GB result, and a 32 GB machine kills it. Here each weight is copied before it is scaled, one at a
time, and the mapped pages stay the files' (18 GB at most, measured).
"""
import sys

from ctranslate2.converters import transformers
from ctranslate2.specs import model_spec

mapped = model_spec.PyTorchVariable.numpy
model_spec.PyTorchVariable.numpy = lambda self: mapped(self).copy()

if __name__ == "__main__":
    sys.exit(transformers.main())
