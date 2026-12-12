"""Read-only, image-only replay of approved SVM. No simulation or robot I/O."""
import ast
import datetime as dt
import hashlib
import importlib
import importlib.metadata as md
import io
import json
import math
import os
from pathlib import Path
import sys
import uuid
import zipfile

ROOT_NAME = 'PAI_MobileManipulation_2026_20261129_160746_b0974b'
LABELS = ('cube', 'cylinder', 'sphere')
HASHES = {
 'baseline/ai_hand/models/threeclass_matched_model_r1.joblib':'9c6a4c582fa35705e525c6deed7e8caf228c79ef623c012c8b8a3e30d7d17ad8',
 'baseline/ai_hand/project_code/stage5/code/stage5_ai_camera_v2.py':'ded91a3dfac0a3b08279d626f2d55e873540c5bc43e6eb8104f38a6983af5288',
 'baseline/archives/PAI_OP015_Private_Run_Evidence.zip':'be37825fd1566d0db2ba1c6bec92f4c683af0b7f0acdbff3e646b28c31bdcf86',
}
VERSIONS = {'mujoco':('mujoco','3.14.0'),'numpy':('numpy','2.2.3'),'scikit-learn':('sklearn','1.6.1'),'scipy':('scipy','1.15.2'),'joblib':('joblib','1.4.2'),'pillow':('PIL','11.1.0'),'imageio':('imageio','2.38.2'),'imageio-ffmpeg':('imageio_ffmpeg','0.8.1')}
CFG_HASH = '00028c84580b2bb31779a712b218811a1de777effe6d6643ce8f364383d32c63'

def require(ok,msg):
    if not ok: raise RuntimeError(msg)

def local(path):
    p=Path(path).absolute()
    for q in (p,*p.parents):
        st=q.lstat()
        require(not q.is_symlink() and not getattr(st,'st_reparse_tag',0) and not getattr(st,'st_file_attributes',0)&0x441400, 'Unverified file attributes: '+str(q))
    return p

def sha(p):
    with local(p).open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()

def read_feature(source):
    tree=ast.parse(local(source).read_bytes())
    nodes=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in ('check','features')]
    require(len(nodes)==2 and all(not n.decorator_list for n in nodes),'Unexpected feature source')
    ns={'math':math}
    exec(compile(ast.Module(body=nodes,type_ignores=[]),str(source),'exec'),ns)
    return ns['features']

def main():
    require(os.name=='nt','Expected Windows')
    require(sys.version_info[:3]==(3,13,2) and sys.dont_write_bytecode,'Expected Python 3.13.2 with -B')
    downloads=local(Path.home()/'Downloads'); root=local(downloads/ROOT_NAME)
    old=local(downloads/'PAI_HandSort_2026'); cfg=old/'.venv'/'pyvenv.cfg'
    require(Path(sys.executable)==old/'.venv'/'Scripts'/'python.exe','Unexpected Python executable')
    logdir=local(root/'logs')
    path=logdir/('OP003_Report_'+dt.datetime.now().strftime('%Y%m%d_%H%M%S')+'_'+uuid.uuid4().hex[:6]+'.json')
    report={'operation':'OP003','status':'BLOCKED','simulation_started':False,'motion_executed':False,'training_executed':False,'physical_isolation':'NOT_TESTED','runtime_imports':{},'regression':[],'historical_test':{},'safety_tests':{}}
    try:
        require(sha(cfg)==CFG_HASH,'Shared environment configuration changed')
        prep=json.loads(local(logdir/'OP002_Report.json').read_text(encoding='utf-8'))
        require(prep['status']=='PASS_STATIC_PREPARATION' and Path(prep['project_root'])==root,'OP002 gate failed')
        for name,h in HASHES.items(): require(sha(root/name)==h,'Approved source hash mismatch: '+name)
        print('APPROVED_INPUT_HASHES: PASS',flush=True)
        # No package copying or installation. Import only, with no simulator object creation.
        for package,(module,expected) in VERSIONS.items():
            version=md.version(package)
            require(version==expected,'Package version mismatch: '+package+' '+version)
            mod=importlib.import_module(module)
            actual=getattr(mod,'__version__',None)
            if actual is not None: require(str(actual)==expected,'Imported module version mismatch: '+package+' '+str(actual))
            report['runtime_imports'][package]={'version':version,'module_path':str(getattr(mod,'__file__',''))}
            print('IMPORT_'+package.upper().replace('-','_')+': PASS '+version,flush=True)
        import numpy as np
        import joblib
        from PIL import Image
        from sklearn.pipeline import Pipeline
        from sklearn.preprocessing import StandardScaler
        from sklearn.svm import SVC
        feature=read_feature(root/list(HASHES)[1])
        # Only the user's approved model, verified against OP002 and previous package.
        bundle=joblib.load(root/list(HASHES)[0])
        require(tuple(bundle.get('labels',()))==LABELS and bundle.get('input_kind')=='RGB image pixels','Unexpected model metadata')
        threshold=float(bundle['confidence_threshold']); require(math.isfinite(threshold) and .80<=threshold<=1,'Invalid confidence threshold')
        clf=bundle['pipeline']; require(type(clf) is Pipeline and [type(s) for _,s in clf.steps]==[StandardScaler,SVC],'Unexpected pipeline')
        classes=list(map(int,clf.classes_)); require(sorted(classes)==[0,1,2] and clf.n_features_in_==1672,'Unexpected class indices or feature count')
        def predict(pic):
            x=feature(pic.convert('RGB')); require(x.shape==(1672,) and bool(np.isfinite(x).all()),'Invalid feature vector')
            pred=int(clf.predict(x.reshape(1,-1))[0]); require(pred in classes,'Unknown prediction')
            probs=clf.predict_proba(x.reshape(1,-1))[0]; require(len(probs)==3 and bool(np.isfinite(probs).all()) and bool(((probs>=0)&(probs<=1)).all()),'Invalid probabilities')
            conf=float(probs[classes.index(pred)]); return LABELS[pred],conf
        def allowed(pred,conf): return pred=='cube' and math.isfinite(conf) and threshold<=conf<=1
        print('VERIFIED_MODEL_LOAD: PASS',flush=True)
        with zipfile.ZipFile(root/list(HASHES)[2]) as z:
            require(z.testzip() is None,'Evidence ZIP CRC failed')
            history=json.loads(z.read('reports/threeclass_retraining.json'))
            require(history['status']=='PASS' and history['test_count']==180 and history['test_accuracy']>=.95 and min(history['test_recall'])>=.95,'Prior evaluation report missing')
            for expected in LABELS:
                raw=z.read('physical_evidence/'+expected+'_ai_image.png')
                with Image.open(io.BytesIO(raw)) as pic: pred,conf=predict(pic)
                row={'expected':expected,'prediction':pred,'confidence':conf,'transport_allowed':allowed(pred,conf),'image_sha256':hashlib.sha256(raw).hexdigest()}
                report['regression'].append(row); print('CAMERA_REPLAY:',json.dumps(row),flush=True)
                require(pred==expected and conf>=threshold and allowed(pred,conf)==(expected=='cube'),'Camera regression failed: '+expected)
        print('CAMERA_REGRESSION: 3/3 PASS',flush=True)
        try: predict(Image.new('RGB',(256,256),(70,80,90)))
        except RuntimeError: report['safety_tests']['no_object_rejected']=True
        else: raise RuntimeError('Blank image not rejected')
        cases=[('cube',1.,True),('cube',threshold-.01,False),('cube',float('nan'),False),('cube',float('inf'),False),('cube',1.1,False),('cylinder',.99,False),('sphere',.99,False),('unknown',.99,False)]
        require(all(allowed(p,c)==v for p,c,v in cases),'Transport eligibility guard test failed')
        report['safety_tests']['eligibility_cases_passed']=len(cases)
        print('OFFLINE_ELIGIBILITY_GUARDS: 9/9 PASS',flush=True)
        legacy=old/'stage5'/'outputs'/'OP008A_20261122_162014_9c8ebaed'/'dataset'
        sphere=old/'stage5sphere'/'outputs'/'OP010S_20261123_184532_818dafbf'/'dataset'
        matched=old/'stage_sphere_ai_r1'/'outputs'/'OP013S_R1_20261123_194829_19af7518'/'retrain'/'matched_dataset'
        tests=[(label,domain,base/'test'/label/f'test_{i:03d}.png') for label in LABELS for domain,base in [('legacy',sphere if label=='sphere' else legacy),('matched',matched)] for i in range(30)]
        missing=[str(p) for _,_,p in tests if not p.is_file()]
        if missing:
            report['historical_test']={'status':'NOT_TESTED','missing_count':len(missing),'missing_examples':missing[:10]}
            print('HISTORICAL_TEST_REPLAY: NOT_TESTED | MISSING:',len(missing),flush=True)
        else:
            matrix=np.zeros((3,3),dtype=int); rows=[]
            for expected,domain,p in tests:
                raw=local(p).read_bytes()
                with Image.open(io.BytesIO(raw)) as pic: pred,conf=predict(pic)
                matrix[LABELS.index(expected),LABELS.index(pred)]+=1
                rows.append({'label':expected,'domain':domain,'file':p.name,'prediction':pred,'confidence':conf,'sha256':hashlib.sha256(raw).hexdigest()})
            accuracy=float(np.trace(matrix)/matrix.sum()); recalls=(matrix.diagonal()/matrix.sum(axis=1)).tolist()
            false_transport=sum(allowed(r['prediction'],r['confidence']) for r in rows if r['label']!='cube')
            report['historical_test']={'status':'PASS' if accuracy>=.95 and min(recalls)>=.95 and false_transport==0 else 'FAIL','count':len(rows),'accuracy':accuracy,'recall':recalls,'confusion_matrix':matrix.tolist(),'noncube_transport_allowed':false_transport,'rows':rows,'note':'Replay of previously evaluated test set; not a new independent evaluation.'}
            print('HISTORICAL_TEST_REPLAY:',report['historical_test']['status'],'| N:',len(rows),'| ACCURACY:',accuracy,'| RECALL:',recalls,'| FALSE_TRANSPORT:',false_transport,flush=True)
            require(report['historical_test']['status']=='PASS','Historical test replay failed')
        require(sha(cfg)==CFG_HASH and all(sha(root/n)==h for n,h in HASHES.items()),'Protected inputs changed')
        print('PROTECTED_INPUTS_RECHECK: PASS',flush=True)
        report['status']='PASS_OFFLINE_REUSE' if not missing else 'REVIEW_REQUIRED_TEST_IMAGES_MISSING'
        return 0 if not missing else 2
    except Exception as e:
        report['error']=f'{type(e).__name__}: {e}'; print('OP003_BLOCKED:',report['error'],flush=True); return 1
    finally:
        with path.open('x',encoding='utf-8') as f: json.dump(report,f,indent=2,ensure_ascii=False,allow_nan=False)
        print('SIMULATION_STARTED: NO\nROBOT_MOTION_EXECUTED: NO\nTRAINING_EXECUTED: NO\nPHYSICAL_ISOLATION: NOT_TESTED',flush=True)
        print('OP003_RESULT:',report['status'],flush=True); print('REPORT_SAVED:',path,flush=True)

if __name__=='__main__': sys.exit(main())
