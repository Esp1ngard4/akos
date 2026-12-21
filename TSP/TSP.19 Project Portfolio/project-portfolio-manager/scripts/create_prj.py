#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Create a new, empty Project Register.

    python create_prj.py "Project Register.json" [--scope "Projects"]
                         [--map-root ".."] [--review-days 31]

`--map-root` is where a project's relative Folder starts, relative to the
register (default: the register's own folder). It is stored in the register so
the folders are found wherever it is cloned; a project kept elsewhere is given
an absolute Folder.

**Never use this to reset the live register** - it would destroy the portfolio.
The live register is only ever edited in place, through prj.py.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import registry as R                                            # noqa: E402
import schema as S                                              # noqa: E402


def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("output")
    p.add_argument("--scope", default="Projects")
    p.add_argument("--map-root", default=".",
                   help="where relative project folders start, relative to the register")
    p.add_argument("--review-days", type=int, default=S.REVIEW_DAYS,
                   help="days until an open project's next review (default %d)" % S.REVIEW_DAYS)
    p.add_argument("--force", action="store_true", help="overwrite an existing file")
    args = p.parse_args()

    if os.path.exists(args.output) and not args.force:
        sys.exit("%s already exists. Pass --force to overwrite.\n"
                 "Never use this on a live register - it would destroy the portfolio."
                 % args.output)

    data = R.new(S.KIND, args.scope,
                 {S.PROJECTS: [], S.REVIEWS: [], S.CHANGES: [], S.PORTFOLIOS: []},
                 settings={"fields": S.FIELDS,
                           "vocabularies": S.VOCABULARIES,
                           "map_root": args.map_root.replace("\\", "/"),
                           "review_days": args.review_days})
    R.save(args.output, data)
    print("Created %s" % args.output)
    print("  4 empty collections | project root %s | review every %d days"
          % (args.map_root, args.review_days))
    print("\nNext: add a project")
    print('  python prj.py add "%s" "<Name>" --primary-area "<area>" --folder "<project folder>"'
          % args.output)


if __name__ == "__main__":
    main()
