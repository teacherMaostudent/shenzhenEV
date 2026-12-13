"""Verify stored predictions, actuals and pooled metrics without importing forecaster."""
import argparse
import json
from pathlib import Path
import numpy as np
import pandas as pd


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--data',type=Path,required=True)
    p.add_argument('--results',type=Path,required=True)
    args=p.parse_args()
    original=pd.read_csv(args.data/'charge_1hour/volume.csv',index_col='time',parse_dates=['time'])
    table=pd.read_csv(args.results/'pooled_metrics.csv')
    exports=pd.read_csv(args.results/'last-week-demand-weights.csv',dtype={'TAZID':str}).set_index('TAZID')
    maximum=0.0
    checked=0
    for file in sorted(args.results.glob('predictions_*.npz')):
        name=file.stem.removeprefix('predictions_')
        with np.load(file,allow_pickle=False) as blob:
            truth=blob['truth']; pred=blob['prediction']; ids=blob['tazid'].astype(str)
            assert truth.shape==pred.shape==(8,168,275)
            for fold in range(8):
                actual=original.loc[pd.to_datetime(blob['timestamp'][fold]),ids].to_numpy()
                np.testing.assert_allclose(actual,truth[fold],atol=1e-10,rtol=1e-12)
            for split,sl in [('validation',slice(0,2)),('test',slice(2,8))]:
                actual=truth[sl]; estimate=pred[sl]; error=estimate-actual
                expected={'MAE':np.abs(error).mean(),'RMSE':np.sqrt(np.square(error).mean()),'R2':1-np.square(error).sum()/np.square(actual-actual.mean()).sum(),'WAPE_pct':100*np.abs(error).sum()/actual.sum(),'Peak_MAE':np.abs(error)[actual>=blob['peak_threshold'][sl]].mean()}
                row=table[(table.model==name)&(table.split==split)].iloc[0]
                for key,value in expected.items():
                    diff=abs(float(row[key])-float(value)); maximum=max(maximum,diff)
                    assert diff<1e-8,(name,split,key,diff)
                checked+=1
            np.testing.assert_allclose(exports.loc[ids,name],pred[-1].sum(axis=0),atol=1e-8,rtol=1e-12)
            np.testing.assert_allclose(exports.loc[ids,'actual'],truth[-1].sum(axis=0),atol=1e-8,rtol=1e-12)
    assert checked==24
    report={'status':'passed','pooled_model_split_rows':checked,'max_absolute_metric_difference':maximum,'actuals_match_original_csv_for_all_eight_windows':True,'last_week_weights_match_prediction_sums':True,'boundary':'Independent export/metric consistency check; does not validate unavailable original model or upstream dataset preprocessing.'}
    (args.results/'independent-verification.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps(report,indent=2))


if __name__=='__main__':
    main()
