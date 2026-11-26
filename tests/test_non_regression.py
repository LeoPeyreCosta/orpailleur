"""Les cas de tests/test_regressions.py, un test pytest par cas.

Le script reste lancable seul, et imprime alors le detail de chaque
verification ; ce module ne fait que traduire ses echecs en echecs pytest.
"""

from __future__ import annotations

import pytest

import test_regressions as regressions


@pytest.mark.parametrize("cas", regressions.CAS,
                         ids=[c.__name__.replace("cas_", "", 1) for c in regressions.CAS])
def test_cas(cas):
    regressions.ECHECS.clear()
    cas()
    assert not regressions.ECHECS, "\n".join(regressions.ECHECS)
