"""Small compatibility data models for Groundscope."""


class Comparison:
    def __init__(self, **kwds):
        self.__dict__.update(kwds)
