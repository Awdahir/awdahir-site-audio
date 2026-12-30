"""Are two copies of the list of recordings (index.json) the same list?

    python3 .github/same-list.py saved.json served.json

Ends with 0 if they are, with 1 if they differ or if either cannot be read as a list of recordings.
The job uses it to tell whether GitHub Pages is serving the list that is saved on the gh-pages branch.
It compares what the lists say, not their bytes, so a difference in spacing or line endings does not count.
It needs nothing but Python's standard library.
"""
import json
import sys


def read(path):
    with open(path, encoding='utf-8') as source:
        listing = json.load(source)
    if not isinstance(listing, dict) or not isinstance(listing.get('files'), dict):
        raise ValueError(path + ' is not a list of recordings')
    return listing


def main():
    if len(sys.argv) != 3:
        sys.exit('usage: same-list.py ONE.json OTHER.json')
    try:
        one, other = read(sys.argv[1]), read(sys.argv[2])
    except (OSError, ValueError) as problem:      # a missing file, a page that is not JSON, a JSON that is not a list
        print('cannot compare:', problem)
        sys.exit(1)
    sys.exit(0 if one == other else 1)


if __name__ == '__main__':
    main()
