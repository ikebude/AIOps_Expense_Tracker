"""Server-owner commands.

  python -m ml.admin claim-legacy EMAIL   give the expenses saved before accounts to an account
  python -m ml.admin workspaces           list workspaces with members and expense counts
"""

from __future__ import annotations

import sys

from ml import store
from ml.accounts import AccountError
from ml.auth import get_control_plane


def main(argv: list[str]) -> int:
    control = get_control_plane()
    if argv[:1] == ["claim-legacy"] and len(argv) == 2:
        try:
            control.claim_legacy_workspace(argv[1])
        except AccountError as exc:
            print(exc.message)
            return 1
        print(f"{argv[1]} now owns the 'Before accounts' workspace.")
        return 0
    if argv[:1] == ["workspaces"]:
        for w in control.admin_list_workspaces():
            print(f"{w['id']}  {w['kind']:<8}  members={w['members']:<3} expenses={store.count_expenses(w['id']):<6} {w['name']}")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
