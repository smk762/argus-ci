import importlib
from typing import TYPE_CHECKING

import argus_cortex._compat
import argus_cortex.moderation._http
import argus_cortex.moderation._http as cortex_http
from argus_cortex import _compat
from argus_cortex.moderation import _http
from argus_cortex.moderation import _http as http_helpers
from argus_cortex.moderation._http import CheckFailed
from argus_cortex.moderation._http import post_json as send
from argus_cortex.moderation._http import *
from argus_cortex.moderation._wire.models import Verdict
from argus_cortex.net import _opener
from argus_cortex.wire import make_versioned_base, _strip

from argus_cortex.moderation._http import (
    is_number,
    service_url,
)

if TYPE_CHECKING:
    from argus_cortex.gpu import _Lease


def lazy():
    from argus_cortex.moderation._http import multipart_image

    return multipart_image


def optional():
    try:
        from argus_cortex.limits import _cap
    except ImportError:
        _cap = None
    return _cap


dynamic = importlib.import_module("argus_cortex.moderation._http")
