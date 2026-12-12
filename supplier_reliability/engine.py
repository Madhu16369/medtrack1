"""Beta-Binomial supplier reliability. One posterior per measure; measures are never combined."""
import numpy as np
from scipy.stats import beta as B

def prior(mean=0.8, strength=4.0):
    """Prior Beta(a0, b0) with the given mean and strength (a0 + b0 = pseudo-observations)."""
    return max(mean * strength, 0.01), max((1 - mean) * strength, 0.01)

def posterior(a0, b0, s, f):
    a, b = a0 + s, b0 + f
    return dict(alpha=a, beta=b, mean=a / (a + b), lo=float(B.ppf(.025, a, b)), hi=float(B.ppf(.975, a, b)))

def evidence(n):
    return "Thin" if n < 5 else "Limited" if n < 15 else "Moderate" if n < 30 else "Good"

def prob_better(a1, b1, a2, b2, n=50000, seed=0):
    rng = np.random.default_rng(seed)
    return float((rng.beta(a1, b1, n) > rng.beta(a2, b2, n)).mean())

def density(a, b, points=200):
    x = np.linspace(0.001, 0.999, points)
    return x, B.pdf(x, a, b)
