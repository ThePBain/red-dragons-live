"""Random draws the season simulations share (standings.py's race, ncaa.py's projection), in one small module
so neither has to import the other for them (DESIGN 12.2). Same function and the same calls on the random
generator as before, so every simulation's numbers stay exactly as they were."""
import math


def poisson(lam, rnd):
    """A Poisson draw with mean lam (Knuth's method: one rnd.random() per step, then one more)."""
    l, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= rnd.random()
        if p <= l:
            return k
        k += 1
