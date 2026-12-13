"""Evaluate prediction-to-location transmission using one frozen spatial evaluator."""
import argparse
import hashlib
import importlib.util
import json
import sys
from pathlib import Path
import numpy as np
import pandas as pd


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    parser=argparse.ArgumentParser()
    parser.add_argument('--data',type=Path,required=True)
    parser.add_argument('--weights',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    assert sys.flags.isolated
    script=Path(__file__).with_name('validate_spatial_baselines.py')
    spec=importlib.util.spec_from_file_location('spatial_validation',script)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    # 本对照用共享 12 站贪心方法与 3 km 选址半径，并用 1/3/5 km 评估同一布局；真实需求选址仅作事后参考。
    weights=pd.read_csv(args.weights,dtype={'TAZID':str}).set_index('TAZID')
    ids=sorted(set(weights.index)-{'348'},key=int)
    assert len(ids)==274 and weights.index.is_unique
    zones=pd.read_csv(args.data/'zone-information.csv',dtype={'TAZID':str}).set_index('TAZID').loc[ids]
    sites=pd.read_csv(args.data/'station_information.csv',dtype={'station_id':str})
    sites=sites.sort_values('station_id',key=lambda s:s.astype(int)).drop_duplicates(['longitude','latitude']).reset_index(drop=True)
    distances=module.haversine(zones[['longitude','latitude']],sites[['longitude','latitude']])
    actual=weights.loc[ids,'actual'].to_numpy()
    models=[c for c in weights if c!='actual']
    rows,choices,assignments=[],[],[]
    for name in models+['hindsight_actual_greedy_reference']:
        planning=actual if name=='hindsight_actual_greedy_reference' else weights.loc[ids,name].to_numpy()
        selected,evaluations=module.greedy(distances,planning,3)
        nearest=distances[:,selected].min(axis=1)
        assigned=selected[distances[:,selected].argmin(axis=1)]
        for radius in [1,3,5]:
            rows.append({'model':name,'radius_km':radius,'evaluations':evaluations,'selection_uses_future':name=='hindsight_actual_greedy_reference',**module.metrics(nearest,actual,radius)})
        for j in selected:
            choices.append({'model':name,**sites.iloc[j].to_dict()})
        for i,key in enumerate(ids):
            assignments.append({'model':name,'TAZID':key,'actual_demand':actual[i],'planning_demand':planning[i],'station_id':sites.iloc[assigned[i]].station_id,'distance_km':nearest[i]})
    args.output.mkdir(parents=True,exist_ok=False)
    pd.DataFrame(rows).to_csv(args.output/'metrics.csv',index=False)
    pd.DataFrame(choices).to_csv(args.output/'selected_sites.csv',index=False)
    pd.DataFrame(assignments).to_csv(args.output/'assignments.csv',index=False)
    config={'status':'complete','scope':'New fixed 12-site reconfiguration benchmark; no original cost/capacity/302-candidate reproduction','selection':'Same deterministic greedy maximum coverage; primary radius 3km; 1/5km evaluate same layout','evaluation':'Same final held-out actual week for every forecast; excluded invalid centroid 348','hindsight_reference':'Uses actual future demand deliberately, descriptive greedy reference only, not deployable and not a mathematical upper bound','weights_sha256':hashlib.sha256(args.weights.read_bytes()).hexdigest(),'models':models,'zones':len(ids),'candidates':len(sites),'script_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'metrics_3km':[r for r in rows if r['radius_km']==3]}
    (args.output/'summary.json').write_text(json.dumps(config,ensure_ascii=False,indent=2),encoding='utf-8')
    print(pd.DataFrame(rows).query('radius_km==3').to_string(index=False))


if __name__=='__main__':
    main()
