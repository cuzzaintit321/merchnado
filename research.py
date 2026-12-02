"""Rank manually collected, permitted market observations; never invent sales data."""
import csv, argparse, collections, json
def main():
    p=argparse.ArgumentParser();p.add_argument("input");args=p.parse_args()
    groups=collections.defaultdict(list)
    with open(args.input,newline="") as f:
        for r in csv.DictReader(f):
            if not r["source_url"].startswith("https://") or not r["observed_at"]: raise ValueError("Source URL and observation date required")
            groups[r["niche"].strip().lower()].append(r)
    result=[{"niche":n,"observations":len(rows),"sources":sorted({r["source_url"] for r in rows}),"brief":"Create original apparel artwork for the "+n+" audience. Do not reproduce existing designs, slogans, brands or characters."} for n,rows in groups.items()]
    print(json.dumps(sorted(result,key=lambda x:-x["observations"]),indent=2))
if __name__=="__main__":main()
