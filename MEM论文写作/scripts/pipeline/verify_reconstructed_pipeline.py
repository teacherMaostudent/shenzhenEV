"""Independent accounting and TOPSIS verification of reconstructed CSV outputs."""
import argparse
import json
from pathlib import Path
import numpy as np
import pandas as pd


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--results',type=Path,required=True)
    args=parser.parse_args();p=args.results
    cfg=json.loads((p/'config.json').read_text(encoding='utf-8'))
    plans=json.loads((p/'spatial-alternatives.json').read_text(encoding='utf-8'))
    metrics=pd.read_csv(p/'plan-metrics.csv');sites=pd.read_csv(p/'site-capacities.csv',dtype={'station_id':str})
    zones=pd.read_csv(p/'zone-service.csv',dtype={'TAZID':str});flows=pd.read_csv(p/'flows.csv',dtype={'TAZID':str,'station_id':str})
    ranks=pd.read_csv(p/'ranking.csv');recs=pd.read_csv(p/'recommendations.csv')
    demand=pd.read_csv(p/'demand-weights.csv',dtype={'TAZID':str}).set_index('TAZID')
    candidates=pd.read_csv(p/'candidate-locations.csv',dtype={'station_id':str}).set_index('station_id')
    coords=candidates[['longitude','latitude']].to_numpy()
    assert len(candidates)==1351 and len(demand)==274
    with np.load(p/'distance-km.npz',allow_pickle=False) as distance:
        dm=distance['distance_km'];zmap={x:i for i,x in enumerate(distance['TAZID'])};smap={x:i for i,x in enumerate(distance['station_id'])}
        assert np.isfinite(dm).all() and dm.max()<100
        actual_d=dm[[zmap[x] for x in flows.TAZID],[smap[x] for x in flows.station_id]]
        np.testing.assert_allclose(flows.distance_km,actual_d,atol=1e-10)
    assert (flows.energy_kwh>=0).all() and (flows.distance_km<=cfg['service_radius_km']+1e-10).all()
    byplan={x['plan_id']:set(x['station_ids']) for x in plans}
    groupkeys=['scenario','plan_id','split'];max_error=0.;count=0
    for key,row in metrics.set_index(groupkeys).iterrows():
        scenario,planid,split=key
        mask=lambda f:(f.scenario==scenario)&(f.plan_id==planid)&(f.split==split)
        ss=sites[mask(sites)];zz=zones[mask(zones)];ff=flows[mask(flows)]
        assert len(ss)==ss.station_id.nunique()==cfg['selected_locations']
        assert set(ss.station_id)==byplan[planid] and set(zz.TAZID)==set(demand.index)
        assert (ss.piles==np.floor(ss.piles)).all() and ss.piles.between(cfg['minimum_piles_per_selected_location'],cfg['maximum_piles_per_selected_location']).all()
        capacities=ss.piles*ss.daily_kwh_per_pile_assumed*cfg['horizon_hours']/24
        np.testing.assert_allclose(ss.weekly_capacity_kwh,capacities,atol=1e-8)
        station_flow=ff.groupby('station_id').energy_kwh.sum().reindex(ss.station_id,fill_value=0).to_numpy()
        zone_flow=ff.groupby('TAZID').energy_kwh.sum().reindex(zz.TAZID,fill_value=0).to_numpy()
        np.testing.assert_allclose(ss.assigned_kwh,station_flow,atol=1e-6,rtol=1e-10)
        np.testing.assert_allclose(zz.served_kwh,zone_flow,atol=1e-6,rtol=1e-10)
        true_demand=demand.loc[zz.TAZID,'planning_kwh' if split=='planning' else 'actual_kwh'].to_numpy()
        np.testing.assert_allclose(zz.demand_kwh,true_demand,atol=1e-7)
        np.testing.assert_allclose(zz.unserved_kwh,true_demand-zone_flow,atol=1e-6)
        assert np.all(station_flow<=capacities.to_numpy()+1e-4) and np.all(zone_flow<=true_demand+1e-4)
        served=float(ff.energy_kwh.sum());total=float(true_demand.sum())
        expected={'served_kwh':served,'unserved_kwh':total-served,'served_fraction':served/total,'total_piles':float(ss.piles.sum())}
        if served>0:expected['served_mean_distance_km']=float((ff.energy_kwh*ff.distance_km).sum()/served)
        for name,value in expected.items():
            error=abs(float(row[name])-value);max_error=max(max_error,error)
            assert error<1e-4,(key,name,error)
        count+=1
    a=sites[sites.split=='planning'].set_index(['scenario','plan_id','station_id']).piles.sort_index()
    b=sites[sites.split=='test'].set_index(['scenario','plan_id','station_id']).piles.sort_index()
    pd.testing.assert_series_equal(a,b)
    ranking_groups=0
    for (scenario,preference),group in ranks.groupby(['scenario','preference']):
        part=metrics[(metrics.scenario==scenario)&(metrics.split=='planning')].set_index('plan_id').loc[group.plan_id]
        matrix=part[cfg['criteria']].to_numpy(float);span=np.ptp(matrix,axis=0)
        norm=np.zeros_like(matrix);valid=span>0
        norm[:,valid]=(matrix[:,valid]-matrix[:,valid].min(axis=0))/span[valid]
        for j,benefit in enumerate(cfg['benefit_flags']):
            if not benefit and valid[j]:norm[:,j]=1-norm[:,j]
        w=np.array(cfg['ranking_preferences'][preference],float);w/=w.sum();v=norm*w
        good=np.linalg.norm(v-v.max(axis=0),axis=1);bad=np.linalg.norm(v-v.min(axis=0),axis=1)
        score=np.divide(bad,good+bad,out=np.full(len(bad),.5),where=(good+bad)>0)
        np.testing.assert_allclose(group.planning_topsis_score,score,atol=1e-9)
        best=sorted(zip(group.plan_id,score),key=lambda r:(-r[1],r[0]))[0][0]
        rec=recs[(recs.scenario==scenario)&(recs.preference==preference)].iloc[0]
        assert rec.plan_id==best and not bool(rec.selection_uses_test)
        ranking_groups+=1
    report={'status':'passed','plan_scenario_split_rows':count,'ranking_groups':ranking_groups,'max_absolute_accounting_difference':max_error,'checks':['flow energy conservation','no demand double-count','weekly throughput bound','fixed capacity on test week','radius and ID mapping','independent minmax TOPSIS and recommendation choice'],'boundary':'Verifies arithmetic and declared scenario constraints, not real cost, grid, land or queuing feasibility.'}
    (p/'independent-verification.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps(report,indent=2))


if __name__=='__main__':
    main()
