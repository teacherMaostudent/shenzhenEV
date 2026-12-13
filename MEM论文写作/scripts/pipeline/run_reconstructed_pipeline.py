"""Rebuild forecast -> spatial alternatives -> capacity allocation -> TOPSIS.

Run from the thesis repository with isolated Python. This is a new, explicitly
parameterized scenario case, never a claim to reproduce the missing old project.
"""
import argparse
import hashlib
import importlib.util
import importlib.metadata
import json
from pathlib import Path
import subprocess
import sys
import time
import numpy as np
import pandas as pd
from pymoo.algorithms.moo.nsga2 import NSGA2
from pymoo.optimize import minimize

ROOT=Path(__file__).resolve().parents[2]


def load_module(filename,name):
    spec=importlib.util.spec_from_file_location(name,ROOT/'scripts'/filename)
    obj=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(obj)
    return obj


def sha(path):
    h=hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):
            h.update(block)
    return h.hexdigest()


def derive_throughput_percentiles(raw, percentiles):
    """Observed per-pile daily throughput percentiles from raw 5-minute volume."""
    si=pd.read_csv(raw/'station_information.csv',dtype={'station_id':str})
    charge_dir=raw/'charge_5min'
    rows=[]
    for path in sorted(charge_dir.glob('*.csv'),key=lambda p:int(p.stem)):
        frame=pd.read_csv(path,usecols=['time','volume'])
        volume=pd.to_numeric(frame['volume'],errors='coerce').to_numpy()
        times=pd.to_datetime(frame['time'],errors='coerce')
        present=~np.isnan(volume)
        distinct_days=times[present].dt.normalize().nunique() if present.any() else 0
        rows.append({'station_id':path.stem,'total_volume_kwh':float(np.nansum(volume)),'distinct_days':int(distinct_days)})
    throughput=pd.DataFrame(rows).merge(si[['station_id','charge_count']],on='station_id',how='left')
    valid=throughput[(throughput.distinct_days>0)&(throughput.charge_count>0)].copy()
    valid['daily_per_pile_kwh']=valid.total_volume_kwh/(valid.distinct_days*valid.charge_count)
    return {int(p):float(valid.daily_per_pile_kwh.quantile(p/100)) for p in percentiles}


def save(path,obj):
    path.write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')


def main():
    sys.stdout.reconfigure(encoding='utf-8');sys.stderr.reconfigure(encoding='utf-8')
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data',type=Path,required=True)
    parser.add_argument('--raw',type=Path,required=True,help='.../20220901-20230228_station-raw for per-pile throughput derivation')
    # 调参入口：复制 schema/reconstruction.config.json 后用 --config 指定新版。内含预测方案、空间半径、NSGA-II、容量情景、桩数和偏好。
    parser.add_argument('--config',type=Path,default=ROOT/'schema/reconstruction.config.json')
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    assert sys.flags.isolated and Path.cwd().resolve()==ROOT
    data=args.data.resolve();raw=args.raw.resolve();out=args.output.resolve()
    assert out!=data and data not in out.parents and out!=raw and raw not in out.parents
    cfg=json.loads(args.config.read_text(encoding='utf-8'))
    assert cfg['horizon_hours']==168 and cfg['selected_locations']==12
    assert cfg['service_radius_km']>0
    # P50/P75/P90 控制观测单桩日吞吐量情景，不是额定电网能力；搜索固定为 168 小时与 12 个位置。
    basis=cfg['capacity_basis'];assert basis['percentiles'] and all(0<p<100 for p in basis['percentiles'])
    throughput_percentiles=derive_throughput_percentiles(raw,basis['percentiles'])
    assert all(v>0 for v in throughput_percentiles.values())
    capacity_scenarios=[{'name':f"throughput_p{p}",'percentile':int(p),'daily_capacity_kwh_per_pile':throughput_percentiles[p]} for p in basis['percentiles']]
    assert all(s['daily_capacity_kwh_per_pile']>0 for s in capacity_scenarios)
    out.mkdir(parents=True,exist_ok=False)
    save(out/'config.json',cfg)
    steps=[]
    def run_step(name,script,arguments):
        start=time.perf_counter();command=[sys.executable,'-I','-X','utf8',str(ROOT/'scripts'/script),*map(str,arguments)]
        with (out/f'{name}.log').open('w',encoding='utf-8') as log:
            result=subprocess.run(command,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
        steps.append({'step':name,'command':command,'exit_code':result.returncode,'seconds':time.perf_counter()-start,'log':f'{name}.log'})
        save(out/'steps.json',steps)
        if result.returncode:raise RuntimeError(f'{name} failed; see {out/name}.log')
        print(f'{name}: passed',flush=True)
    run_step('planning-core-tests','siting/test_planning_core.py',[])
    run_step('forecasting','forecasting/validate_forecasting.py',['--data',data,'--output',out/'forecasting'])
    run_step('forecast-export-verification','forecasting/verify_forecast_exports.py',['--data',data,'--results',out/'forecasting'])
    core=load_module('siting/planning_core.py','reconstructed_planning_core')
    spatial=load_module('siting/validate_spatial_baselines.py','reconstructed_spatial')
    spatial.self_test()
    files=[data/'zone-information.csv',data/'station_information.csv',data/'distance.csv',data/'charge_1hour/volume.csv']
    hashes={str(p):sha(p) for p in files}
    weights=pd.read_csv(out/'forecasting/last-week-demand-weights.csv',dtype={'TAZID':str}).set_index('TAZID')
    assert weights.index.is_unique and cfg['forecast_model'] in weights
    excluded=cfg['exclude_invalid_centroid_ids']
    ids=sorted(set(weights.index)-set(excluded),key=int)
    zones=pd.read_csv(data/'zone-information.csv',dtype={'TAZID':str}).set_index('TAZID').loc[ids]
    sites=pd.read_csv(data/'station_information.csv',dtype={'station_id':str,'TAZID':str})
    assert sites.station_id.is_unique
    raw_sites=len(sites)
    sites=sites.sort_values('station_id',key=lambda x:x.astype(int)).drop_duplicates(['longitude','latitude']).reset_index(drop=True)
    for frame in [zones,sites]:
        assert frame.longitude.between(113,115.5).all() and frame.latitude.between(22,23.5).all()
    d=spatial.haversine(zones[['longitude','latitude']],sites[['longitude','latitude']])
    assert np.isfinite(d).all() and d.max()<100
    plan=weights.loc[ids,cfg['forecast_model']].to_numpy();actual=weights.loc[ids,'actual'].to_numpy()
    assert np.isfinite(plan).all() and (plan>=0).all() and plan.sum()>0
    radius=cfg['service_radius_km'];k=cfg['selected_locations']
    pd.DataFrame({'TAZID':ids,'planning_kwh':plan,'actual_kwh':actual}).to_csv(out/'demand-weights.csv',index=False)
    sites.to_csv(out/'candidate-locations.csv',index=False)
    np.savez_compressed(out/'distance-km.npz',distance_km=d,TAZID=np.array(ids),station_id=sites.station_id.to_numpy(dtype=str))
    portfolio={};search=[]
    def add(selected,source):
        key=tuple(sorted(map(int,selected)))
        assert len(key)==len(set(key))==k
        portfolio.setdefault(key,[]).append(source)
    selected,n=spatial.greedy(d,plan,radius);add(selected,'greedy_maximum_coverage')
    search.append({'method':'greedy','evaluations':n})
    criteria=np.column_stack([(d<=radius).T@plan/plan.sum(),d.T@plan/plan.sum()])
    score=core.topsis(criteria,[1,1],[True,False])['scores']
    add(np.lexsort((np.arange(len(sites)),-score))[:k],'single_site_minmax_TOPSIS')
    for seed in cfg['nsga']['seeds']:
        start=time.perf_counter();rng=np.random.default_rng(seed)
        alg=NSGA2(pop_size=cfg['nsga']['population'],sampling=spatial.SetSampling(rng),crossover=spatial.SetCrossover(rng),mutation=spatial.SetMutation(rng),eliminate_duplicates=True)
        res=minimize(spatial.SpatialProblem(d,plan,radius),alg,('n_gen',cfg['nsga']['generations']),seed=seed)
        for row in np.atleast_2d(res.X):add(row,f'NSGA-II_seed_{seed}')
        search.append({'method':'NSGA-II','seed':seed,'evaluations':int(res.algorithm.evaluator.n_eval),'front_size':len(np.atleast_2d(res.X)),'seconds':time.perf_counter()-start})
        print(f'Spatial seed {seed}: {len(np.atleast_2d(res.X))} alternatives',flush=True)
    plans=[]
    for i,(selected,sources) in enumerate(sorted(portfolio.items())):
        plans.append({'plan_id':f'P{i:04d}','indices':list(selected),'sources':sources,'station_ids':sites.iloc[list(selected)].station_id.tolist()})
    save(out/'spatial-alternatives.json',plans);save(out/'spatial-search.json',search)
    metrics=[];site_rows=[];flow_rows=[];zone_rows=[];rank_rows=[];recommendations=[]
    days=cfg['horizon_hours']/24
    for scenario in capacity_scenarios:
        sn=scenario['name'];daily=scenario['daily_capacity_kwh_per_pile']
        scenario_plan=[]
        for p in plans:
            idx=np.array(p['indices']);dm=d[:,idx]
            nearest=dm.argmin(axis=1);covered=dm.min(axis=1)<=radius
            preliminary=np.bincount(nearest[covered],weights=plan[covered],minlength=k)
            piles=core.size_piles(preliminary,np.ones(k,dtype=bool),cfg['horizon_hours'],daily,cfg['minimum_piles_per_selected_location'],cfg['maximum_piles_per_selected_location'])
            capacity=piles*daily*days
            for split,demand in [('planning',plan),('test',actual)]:
                allocation=core.allocate(demand,dm,capacity,radius)
                flow=allocation['flows_kwh'];served_by_site=flow.sum(axis=0);served_by_zone=flow.sum(axis=1)
                assert np.all(flow>=-1e-7) and np.all(served_by_site<=capacity+1e-4) and np.all(served_by_zone<=demand+1e-4)
                assert not np.any((flow>1e-7)&(dm>radius))
                rec={'scenario':sn,'plan_id':p['plan_id'],'split':split,'total_piles':int(piles.sum()),'weekly_capacity_kwh':float(capacity.sum()),'served_kwh':float(allocation['served_kwh']),'unserved_kwh':float(allocation['unserved_kwh'].sum()),'served_fraction':float(allocation['served_fraction']),'served_mean_distance_km':allocation['served_mean_distance_km'],'capacity_violation_kwh':float(allocation['capacity_violation_kwh']),'demand_violation_kwh':float(allocation['demand_violation_kwh']),'geometric_coverage_fraction':float(demand[covered].sum()/demand.sum())}
                metrics.append(rec)
                if split=='planning':scenario_plan.append(rec)
                for j,site_index in enumerate(idx):
                    site_rows.append({'scenario':sn,'plan_id':p['plan_id'],'split':split,'station_id':sites.iloc[site_index].station_id,'piles':int(piles[j]),'daily_kwh_per_pile_assumed':daily,'weekly_capacity_kwh':float(capacity[j]),'assigned_kwh':float(served_by_site[j])})
                for i,zone in enumerate(ids):
                    zone_rows.append({'scenario':sn,'plan_id':p['plan_id'],'split':split,'TAZID':zone,'demand_kwh':float(demand[i]),'served_kwh':float(served_by_zone[i]),'unserved_kwh':float(demand[i]-served_by_zone[i])})
                for i,j in zip(*np.where(flow>0)):
                    flow_rows.append({'scenario':sn,'plan_id':p['plan_id'],'split':split,'TAZID':ids[i],'station_id':sites.iloc[idx[j]].station_id,'energy_kwh':float(flow[i,j]),'distance_km':float(dm[i,j])})
        eligible=[r for r in scenario_plan if r['served_mean_distance_km'] is not None]
        if not eligible:raise RuntimeError(f'No serving alternative for scenario {sn}')
        matrix=np.array([[r[c] for c in cfg['criteria']] for r in eligible])
        for preference,pref_weights in cfg['ranking_preferences'].items():
            ranking=core.topsis(matrix,pref_weights,cfg['benefit_flags'])
            order=sorted(range(len(eligible)),key=lambda i:(-float(ranking['scores'][i]),eligible[i]['plan_id']))
            for rank,i in enumerate(order,1):
                rank_rows.append({'scenario':sn,'preference':preference,'rank':rank,'plan_id':eligible[i]['plan_id'],'planning_topsis_score':float(ranking['scores'][i]),'constant_criteria':json.dumps([cfg['criteria'][j] for j in ranking['constant_columns']]),'normalized_weights':json.dumps(ranking['normalized_weights'].tolist())})
            chosen=eligible[order[0]]['plan_id']
            test=next(r for r in metrics if r['scenario']==sn and r['plan_id']==chosen and r['split']=='test')
            recommendations.append({'scenario':sn,'preference':preference,'plan_id':chosen,'selection_uses_test':False,**{f'test_{key}':test[key] for key in ['served_fraction','served_mean_distance_km','unserved_kwh','capacity_violation_kwh']},'piles':test['total_piles']})
        print(f'{sn}: evaluated {len(plans)} layouts with capacity allocation',flush=True)
    for filename,rows in [('plan-metrics.csv',metrics),('site-capacities.csv',site_rows),('flows.csv',flow_rows),('zone-service.csv',zone_rows),('ranking.csv',rank_rows),('recommendations.csv',recommendations)]:
        pd.DataFrame(rows).to_csv(out/filename,index=False)
    assert all(sha(Path(p))==h for p,h in hashes.items())
    save(out/'throughput-percentiles.json',{'basis':basis,'values_kwh_per_pile_day':throughput_percentiles,'raw_sha256':{'station_information.csv':sha(raw/'station_information.csv'),'pile_rated_power.csv':sha(raw/'pile_rated_power.csv')}})
    summary={'status':'complete','case_type':cfg['scope'],'forecast_model':cfg['forecast_model'],'raw_station_count':raw_sites,'unique_locations':len(sites),'included_zones':len(ids),'excluded_zone_ids':excluded,'excluded_test_demand_fraction':float(weights.loc[excluded,'actual'].sum()/weights.actual.sum()),'spatial_alternatives':len(plans),'capacity_basis':basis,'throughput_percentiles_kwh_per_pile_day':throughput_percentiles,'capacity_scenarios':capacity_scenarios,'ranking_criteria':cfg['criteria'],'test_period':'2023-02-22 through 2023-02-28; same final week as rebuilt forecasts','recommendations':recommendations,'limits':cfg['limitations'],'input_hashes_unchanged':True,'input_sha256':hashes,'config_sha256':sha(args.config),'code_sha256':{str(p.relative_to(ROOT)):sha(p) for p in [Path(__file__).resolve(),ROOT/'scripts/siting/planning_core.py',ROOT/'scripts/siting/validate_spatial_baselines.py',ROOT/'scripts/forecasting/validate_forecasting.py']},'versions':{x:importlib.metadata.version(x) for x in ['numpy','pandas','scipy','pymoo']}}
    save(out/'summary.json',summary)
    table=pd.DataFrame(recommendations).query("preference == 'balanced'")
    print(table.to_string(index=False),flush=True)
    print(f'Complete: {out}',flush=True)


if __name__=='__main__':
    main()
