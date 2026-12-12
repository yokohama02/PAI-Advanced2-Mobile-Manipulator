"""OP006A: simulation-only, new-domain supervised training, independent evaluation, then guarded approach.
No hardware APIs or modification of previous sources. Ground truth is
used for scene setup and independent evaluation only, never for drive decisions.
"""
import ast, csv, datetime as dt, hashlib, json, math, os, shutil, stat, sys, uuid
from pathlib import Path
import xml.etree.ElementTree as ET

ROOT_NAME='PAI_MobileManipulation_2026_20261129_160746_b0974b'
OP4='OP004_20261129_162551_f03243'
OP5='OP005_20261129_162951_8288aa'
H2='e4615528c7f1e7fe38498843434b85be56d7969b8e66a6370af50b09fbc45c60'
H3='10b4252f611894bf5f4c1e016bd2a10e592e246b76cd238a36d355a5946a2cdb'
H5='6d350794b37b210b38040d00886f83f6780a5f4ab33828064ff431d3f23c758a'
LABELS=('cube','cylinder','sphere')
WHEELS=('fl','fr','rl','rr')
ARM=tuple('actuator'+str(i) for i in range(1,9))
JOINTS=tuple('joint'+str(i) for i in range(1,8))+('finger_joint1','finger_joint2')

def require(ok,msg):
    if not ok: raise RuntimeError(msg)

def local(p):
    p=Path(p).absolute()
    for a in (p,*p.parents):
        s=a.lstat()
        require(not stat.S_ISLNK(s.st_mode) and not getattr(s,'st_reparse_tag',0) and not getattr(s,'st_file_attributes',0)&0x441400,'Unverified project path: '+str(a))
    return p

def sha(p):
    with local(p).open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()

def inventory(folder,items):
    for n,h in items.items():
        p=Path(n); require(not p.is_absolute() and '..' not in p.parts,'Invalid inventory path')
        require(sha(folder/p)==h,'Hash mismatch: '+str(folder/p))

def eligible(label,confidence,threshold):
    return label=='cube' and math.isfinite(confidence) and threshold<=confidence<=1.

def command(error_x,error_y,valid,elapsed):
    if not valid or not all(math.isfinite(x) for x in (error_x,error_y,elapsed)) or abs(error_y)>.035 or elapsed>12 or error_x<-.035: return None
    if error_x<=.012: return 0.
    return min(.5,max(.09,5*error_x),.10+.8*elapsed)

def selftest():
    assert command(.1,0,True,1)==.5
    assert command(.009,0,True,1)==0
    assert command(.1,.1,True,1) is None
    assert command(.1,0,False,1) is None
    assert command(float('nan'),0,True,1) is None
    assert command(.1,0,True,13) is None
    assert command(-.05,0,True,1) is None
    assert not eligible('sphere',.999,.8) and not eligible('cube',.79,.8)
    print('OFFLINE_GUARDS: 8/8 PASS',flush=True)

def fit_new_classifier(X,y):
    import numpy as np
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import StandardScaler
    from sklearn.svm import SVC
    scaler=StandardScaler().fit(X)
    scaler.scale_=np.maximum(scaler.scale_,.05)
    svc=SVC(kernel='rbf',C=10.,gamma='scale',probability=True,random_state=20261129)
    svc.fit(scaler.transform(X),y)
    return Pipeline([('scaler',scaler),('svc',svc)])

def main(root):
    require(os.name=='nt' and sys.version_info[:3]==(3,13,2),'Expected Windows Python 3.13.2')
    root=local(root); require(root.name==ROOT_NAME,'Unexpected project root')
    out=local(root/'outputs')/('OP006A_'+dt.datetime.now().strftime('%Y%m%d_%H%M%S')+'_'+uuid.uuid4().hex[:6]);out.mkdir()
    report={'operation':'OP006A','status':'BLOCKED','steps':0,'training_executed':False,'hardware_interface_used':False,'physical_isolation':'USER_CONFIRMED_NOT_INDEPENDENTLY_VERIFIED','evaluation':{},'approach':{},'source_integrity':'NOT_TESTED','fault_latched':False}
    d=None; wheels=[]; protected=None
    try:
        r2=root/'logs'/'OP002_Report.json';r3=root/'logs'/'OP003_Report_20261129_161629_90d2e6.json';r5=root/'outputs'/OP5/'OP005_Report.json';r4=root/'outputs'/OP4/'OP004_Report.json'
        for p,h in [(r2,H2),(r3,H3),(r5,H5)]:require(sha(p)==h,'Prior report hash mismatch: '+p.name)
        prep=json.loads(r2.read_text(encoding='utf-8'));a3=json.loads(r3.read_text(encoding='utf-8'));a5=json.loads(r5.read_text(encoding='utf-8'));a4=json.loads(r4.read_text(encoding='utf-8'))
        require(a3['status']=='PASS_OFFLINE_REUSE' and a5['status']=='PASS_SIMULATION_MOTION' and a4['status']=='PASS_STATIC_MODEL','Prior gate failed')
        require(sha(r4)==a5['op004_report_sha256'],'OP004 report changed')
        require(Path(sys.executable)==Path(prep['python_executable']),'Wrong Python interpreter')
        prior=local(root/'outputs'/OP4/'scene_copy'); inv=a4['model_inventory']; original=prep['panda_asset_inventory']
        require(set(inv)==set(original) and all(inv[n]==h for n,h in original.items() if n not in ('panda.xml','scene.xml')),'Model inventory mismatch')
        require(inv['scene.xml']==a5['scene_sha256'],'Scene hash differs from OP005')
        failed=local(root/'outputs'/'OP006_20261129_164708_53166d')
        failed_inventory={'OP006_Report.json': 'ed2cda58c03ed4885293ad26fc2a0f0b90c9b20d6741f02f983a66f3e4c7e059', 'cube/evaluation/0_0_ai.png': 'e03b363774f1b268ddae5207fac2d92370d0ba97e78f8b43598acdd219370de2', 'cylinder/evaluation/0_0_ai.png': 'a1d773681aefbc6eb3928676945f7783bdc8d91489b774ed84cee5ff69a3a9c6', 'sphere/evaluation/0_0_ai.png': '494256deea6a72abfb9f855ee7d55978e84496e11c518429964833d1537a1aa1'}
        def protected():
            inventory(failed,failed_inventory)
            for p,h in [(r2,H2),(r3,H3),(r5,H5),(r4,a5['op004_report_sha256'])]:require(sha(p)==h,'Gate changed: '+p.name)
            inventory(prior,inv); inventory(root/'assets'/'mujoco_menagerie'/'franka_emika_panda',original)
            for n,k in [('PAI_ThreeRuns_GitHub_READY_83188_20261031.zip','mobile_robot'),('PAI_OP015_Public_GitHub_Code_And_Models.zip','ai_hand'),('PAI_OP015_Private_Run_Evidence.zip','private_evidence')]:
                h=prep['archive_checks'][k]['sha256'];require(sha(root/'baseline'/'archives'/n)==h and sha(root.parent/n)==h,'Archive changed: '+n)
            for k in ('mobile_robot','ai_hand'):inventory(root/'baseline'/k,prep['archive_checks'][k]['extracted_inventory'])
            require(sha(Path(sys.executable).parent.parent/'pyvenv.cfg')==prep['venv_config_sha256'],'Shared Python config changed')
        protected();require(json.loads((failed/'OP006_Report.json').read_text(encoding='utf-8'))['status']=='BLOCKED','Previous failure not recorded');print('PROTECTED_INPUTS: PASS',flush=True);selftest()
        import numpy as np
        import mujoco as mj
        import joblib
        from scipy.ndimage import label as cc_label
        from PIL import Image
        from sklearn.pipeline import Pipeline
        from sklearn.preprocessing import StandardScaler
        from sklearn.svm import SVC
        require(mj.__version__=='3.14.0','Wrong MuJoCo version')
        handroot=root/'baseline'/'ai_hand'
        source=handroot/'project_code'/'stage5'/'code'/'stage5_ai_camera_v2.py';model=handroot/'models'/'threeclass_matched_model_r1.joblib'
        require(sha(source)=='ded91a3dfac0a3b08279d626f2d55e873540c5bc43e6eb8104f38a6983af5288' and sha(model)=='9c6a4c582fa35705e525c6deed7e8caf228c79ef623c012c8b8a3e30d7d17ad8','AI inputs changed')
        nodes=[n for n in ast.parse(source.read_bytes()).body if isinstance(n,ast.FunctionDef) and n.name in ('check','features')]
        require(len(nodes)==2 and all(not n.decorator_list for n in nodes),'Feature source unexpected')
        ns={'math':math};exec(compile(ast.Module(body=nodes,type_ignores=[]),str(source),'exec'),ns);features=ns['features']
        bundle=joblib.load(model);clf=bundle['pipeline'];threshold=float(bundle['confidence_threshold'])
        require(tuple(bundle['labels'])==LABELS and bundle['input_kind']=='RGB image pixels' and .8<=threshold<=1 and type(clf) is Pipeline and [type(s) for _,s in clf.steps]==[StandardScaler,SVC] and clf.n_features_in_==1672,'Unexpected AI metadata')
        classes=list(map(int,clf.classes_));require(sorted(classes)==[0,1,2],'Unexpected classes')
        # Diagnostic only: compare old support vectors with the previously rejected inputs.
        diagnostic=[]
        old_scaler,old_svc=[v for _,v in clf.steps]
        require(old_svc.kernel=='rbf','Unexpected old kernel')
        for name in LABELS:
            with Image.open(failed/name/'evaluation'/'0_0_ai.png') as pic:
                x=features(pic.convert('RGB'))
            v=old_scaler.transform(x.reshape(1,-1))[0].astype(np.float64)
            dist=np.sum((old_svc.support_vectors_-v)**2,axis=1)
            exponent=float(old_svc._gamma*np.min(dist));kernel=float(np.exp(-exponent))
            p=int(clf.predict(x.reshape(1,-1))[0]);prob=float(clf.predict_proba(x.reshape(1,-1))[0][classes.index(p)])
            require(math.isfinite(exponent) and math.isfinite(prob),'Invalid old model diagnostic')
            diagnostic.append({'shape':name,'prediction':LABELS[p],'confidence':prob,'min_rbf_exponent':exponent,'max_rbf_similarity':kernel})
        report['old_model_diagnostic']=diagnostic
        print('OLD_MODEL_RBF_DIAGNOSTIC:',json.dumps(diagnostic),flush=True)
        # Only approved local Panda XML; reject external code/plugins before loading.
        def audit_xml(folder):
            for n in ('scene.xml','panda.xml'):
                for el in ET.parse(folder/n).iter():
                    require(el.tag not in ('plugin','extension'),'Plugin prohibited')
                    if el.tag=='include':require(n=='scene.xml' and el.get('file')=='panda.xml','Unexpected include')
                    elif 'file' in el.attrib:
                        p=Path(el.get('file'));require(not p.is_absolute() and '..' not in p.parts,'Unsafe asset path')
        audit_xml(prior)
        m0=mj.MjModel.from_xml_path(str(prior/'scene.xml'));v0=mj.MjData(m0);mj.mj_resetDataKeyframe(m0,v0,m0.key('mm_home').id);mj.mj_forward(m0,v0)
        require((m0.nq,m0.nv,m0.nu)==(20,19,12),'Prior dimensions changed')
        b0=m0.body('mm_base').id; base0=v0.xpos[b0].copy();pads=[]
        for n in ('left_finger','right_finger'):
            b=m0.body(n).id;gs=[g for g in range(m0.ngeom) if m0.geom_bodyid[g]==b and m0.geom_type[g]==mj.mjtGeom.mjGEOM_BOX and m0.geom_contype[g]!=0]
            require(gs,'Finger pad missing');pads.append(max(gs,key=lambda g:np.prod(m0.geom_size[g])))
        grip=np.mean(v0.geom_xpos[pads],axis=0);R=v0.xmat[m0.body('hand').id].reshape(3,3).copy();require(R[2,2]<-.97,'Home hand not downward')
        # Same 75 mm downward pickup geometry as successful OP013S, relative to chassis.
        goal=grip-base0+np.array([0.,0.,-.075]);travel=.24;target=base0+goal+np.array([travel,0,0]);top=float(target[2]-.02)
        require(.44<goal[0]<.80 and abs(goal[1])<.12 and .2<top<1.2,'Pickup geometry outside proposed straight-approach envelope: '+str(goal.tolist()))
        # Additional fixed inspection camera. Pose derived from nominal working envelope, not runtime object labels.
        cam_pos=np.array([.30,-.31,goal[2]+.36]);aim=goal+np.array([travel/2,0,0]);forward=aim-cam_pos;forward/=np.linalg.norm(forward)
        right=np.cross(forward,[0,0,1]);right/=np.linalg.norm(right);up=np.cross(right,forward)
        vec=lambda x:' '.join(format(float(v),'.17g') for v in x)
        yaw0=math.atan2(float(R[1,0]),float(R[0,0]));width=640;height=480
        report['design']={'pickup_relative_m':goal.tolist(),'table_top_m':top,'nominal_travel_m':travel,'inspection_camera_pos_m':cam_pos.tolist(),'camera_fovy_deg':48,'single_candidate_only':True,'camera_normalization':'single red connected component, square crop four times maximum extent, resized to 256x256','threshold':threshold}
        # Build three static evaluation scenes. All three have same camera, color, location, mass and support.
        def build_scene(shape):
            folder=out/shape/'scene_copy';folder.mkdir(parents=True)
            for n,h in inv.items():
                dest=folder/n;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(local(prior/n),dest);require(sha(dest)==h,'Copy mismatch')
            t=ET.parse(folder/'panda.xml');base=t.getroot().find(".//body[@name='mm_base']");require(base is not None,'Base missing')
            ET.SubElement(base,'camera',name='mm_inspection_camera',pos=vec(cam_pos),xyaxes=vec(np.r_[right,up]),fovy='48');t.write(folder/'panda.xml',encoding='utf-8',xml_declaration=True)
            t=ET.parse(folder/'scene.xml');sr=t.getroot();world=sr.find('worldbody');require(world is not None,'No scene worldbody')
            for k in sr.findall('keyframe'):sr.remove(k)
            ET.SubElement(world,'geom',name='mm_pick_table',type='box',pos=vec([target[0],target[1],top/2]),size=vec([.10,.18,top/2]),rgba='.45 .48 .52 1',friction='1 .01 .001')
            obj=ET.SubElement(world,'body',name='mm_object',pos=vec(target+np.array([0,0,.0005])),quat=vec([math.cos(yaw0/2),0,0,math.sin(yaw0/2)]));ET.SubElement(obj,'freejoint',name='mm_object_free')
            sizes={'cube':'.02 .02 .02','cylinder':'.02 .02','sphere':'.02'};types={'cube':'box','cylinder':'cylinder','sphere':'sphere'}
            ET.SubElement(obj,'geom',name='mm_object_geom',type=types[shape],size=sizes[shape],mass='.015',rgba='.9 .17 .08 1',friction='2 .015 .002',condim='4')
            t.write(folder/'scene.xml',encoding='utf-8',xml_declaration=True);audit_xml(folder)
            m=mj.MjModel.from_xml_path(str(folder/'scene.xml'));d=mj.MjData(m)
            require((m.nq,m.nv,m.nu)==(27,25,12) and m.neq==m0.neq,'Unexpected augmented dimensions/constraints')
            for j in range(m0.njnt):
                name=m0.joint(j).name; k=m.joint(name).id;n=7 if int(m0.jnt_type[j])==int(mj.mjtJoint.mjJNT_FREE) else 1
                p=int(m.jnt_qposadr[k]);q=int(m0.jnt_qposadr[j]);d.qpos[p:p+n]=v0.qpos[q:q+n]
            for a in range(m0.nu):d.ctrl[m.actuator(m0.actuator(a).name).id]=v0.ctrl[a]
            keys=ET.SubElement(sr,'keyframe');ET.SubElement(keys,'key',name='mm_pick_home',qpos=vec(d.qpos),ctrl=vec(d.ctrl));t.write(folder/'scene.xml',encoding='utf-8',xml_declaration=True)
            m=mj.MjModel.from_xml_path(str(folder/'scene.xml'));d=mj.MjData(m);mj.mj_resetDataKeyframe(m,d,m.key('mm_pick_home').id);mj.mj_forward(m,d)
            return m,d,folder
        def capture(m,d,renderer,depth=False):
            renderer.update_scene(d,camera='mm_inspection_camera');rgb=np.asarray(renderer.render()).copy();z=None
            if depth:
                renderer.enable_depth_rendering()
                try:renderer.update_scene(d,camera='mm_inspection_camera');z=np.asarray(renderer.render()).copy()
                finally:renderer.disable_depth_rendering()
            return rgb,z
        def segment(rgb):
            a=rgb.astype(np.float32);r,g,b=a.transpose(2,0,1);mask=(r>70)&(r>1.30*g)&(r>1.18*b)&(r-g>30)
            lab,n=cc_label(mask,np.ones((3,3),int));counts=np.bincount(lab.ravel());ids=[i for i in range(1,len(counts)) if counts[i]>=100]
            require(len(ids)==1,'No unique red object candidate')
            ys,xs=np.where(lab==ids[0]);x0,x1=xs.min(),xs.max()+1;y0,y1=ys.min(),ys.max()+1
            side=int(4*max(x1-x0,y1-y0));cx=(x0+x1)/2;cy=(y0+y1)/2;left=int(round(cx-side/2));upper=int(round(cy-side/2))
            require(side>=48 and x0>1 and y0>1 and x1<width-1 and y1<height-1,'Candidate clipped or too small')
            # Padding retains a fixed normalized scale, never inserts a shape or class label.
            crop=Image.fromarray(rgb).crop((left,upper,left+side,upper+side)).resize((256,256),Image.Resampling.BILINEAR)
            return crop,ys,xs
        def infer(rgb):
            crop,ys,xs=segment(rgb);x=features(crop);require(x.shape==(1672,) and np.isfinite(x).all(),'Invalid features')
            p=int(clf.predict(x.reshape(1,-1))[0]);pr=clf.predict_proba(x.reshape(1,-1))[0];require(p in classes and len(pr)==3 and np.isfinite(pr).all() and ((pr>=0)&(pr<=1)).all(),'Invalid prediction')
            return LABELS[p],float(pr[classes.index(p)]),crop,ys,xs
        def locate(m,d,depth,ys,xs):
            # RGB mask plus metric optical-axis depth. Transform using calibrated camera pose and simulated odometry.
            z=depth[ys,xs];good=np.isfinite(z)&(z>.03)&(z<2.);require(np.count_nonzero(good)>=100,'Invalid depth')
            z=z[good];px=xs[good]+.5;py=ys[good]+.5;f=height/(2*math.tan(math.radians(48)/2));cam=np.column_stack(((px-width/2)*z/f,-(py-height/2)*z/f,-z))
            cid=m.camera('mm_inspection_camera').id;rot=d.cam_xmat[cid].reshape(3,3);center=np.median(cam@rot.T+d.cam_xpos[cid],axis=0)
            # Nominal 40 mm object: compensate visible surface-to-center offset, only after cube classification.
            ray=center-d.cam_xpos[cid];ray/=np.linalg.norm(ray);center+=.012*ray
            base=m.body('mm_base').id;return d.xmat[base].reshape(3,3).T@(center-d.xpos[base])
        # The training and test pose grids are fixed before training and disjoint in X.
        # Labels are used only here for supervised learning and independent evaluation.
        train_shifts=(.01,.025,.045,.055,.085,.105,.145,.165,.205,.225,.25,.27)
        train_yaws=(-.20,-.14,-.07,0.,.07,.14,.20)
        test_shifts=(0.,.06,.12,.18,.24)
        test_yaws=(-.10,-.03,.03,.10)
        test_y=(-.009,-.003,.003,.009)
        require(not set(train_shifts)&set(test_shifts),'Training/test pose overlap')
        scenes={}
        for shape in LABELS:
            m,tmp,folder=build_scene(shape);scenes[shape]=(m,folder)
        def pose(m,shift,delta,dy):
            test=mj.MjData(m);mj.mj_resetDataKeyframe(m,test,m.key('mm_pick_home').id)
            test.qpos[int(m.jnt_qposadr[m.joint('mm_base_free').id])]+=shift
            q=int(m.jnt_qposadr[m.joint('mm_object_free').id]);test.qpos[q+1]+=dy
            yaw=yaw0+delta;test.qpos[q+3:q+7]=[math.cos(yaw/2),0,0,math.sin(yaw/2)];mj.mj_forward(m,test)
            return test
        train_x=[];train_labels=[];train_records=[];train_hashes=set()
        for shape in LABELS:
            m,folder=scenes[shape];pics=folder.parent/'training';pics.mkdir()
            with mj.Renderer(m,height=height,width=width) as ren:
                for i,shift in enumerate(train_shifts):
                    for j,delta in enumerate(train_yaws):
                        dy=(-.006,0.,.006)[(i+j)%3]
                        v=pose(m,shift,delta,dy);rgb,_=capture(m,v,ren);crop,_,_=segment(rgb)
                        x=features(crop);require(x.shape==(1672,) and np.isfinite(x).all(),'Invalid training feature')
                        h=hashlib.sha256(rgb.tobytes()).hexdigest()
                        name=f'{i}_{j}';Image.fromarray(rgb).save(pics/(name+'_raw.png'));crop.save(pics/(name+'_ai.png'))
                        train_x.append(x);train_labels.append(LABELS.index(shape));train_hashes.add(h)
                        train_records.append({'shape':shape,'shift_m':shift,'yaw_rad':delta,'lateral_m':dy,'raw_pixel_sha256':h,'file':str((pics/(name+'_raw.png')).relative_to(out))})
            print('TRAINING_IMAGES:',shape,len(train_shifts)*len(train_yaws),flush=True)
        X=np.vstack(train_x);y=np.asarray(train_labels,dtype=int)
        require(X.shape==(252,1672) and np.array_equal(np.bincount(y),[84,84,84]),'Unexpected training set')
        require(len(train_hashes)>=120,'Insufficient distinct training images')
        # Limit amplification of near-constant normalized shape features. Fit ONLY on training data.
        report['training_executed']=True
        clf=fit_new_classifier(X,y)
        classes=list(map(int,clf.classes_));require(classes==[0,1,2],'Unexpected trained classes')
        new_bundle={'labels':LABELS,'input_kind':'RGB image pixels','confidence_threshold':threshold,'pipeline':clf,
                    'training_operation':'OP006A','feature_scale_floor':.05,'feature_source_sha256':sha(source)}
        new_model=out/'mm_threeclass_svm_r1.joblib';require(not new_model.exists(),'Refusing overwrite');joblib.dump(new_bundle,new_model)
        model_hash=sha(new_model);np.savez_compressed(out/'OP006A_Training_Features.npz',X=X,y=y)
        with (out/'OP006A_Training_Manifest.json').open('x',encoding='utf-8') as f:json.dump(train_records,f,indent=2,allow_nan=False)
        report['training']={'count':len(y),'class_counts':[84,84,84],'unique_raw_pixel_hashes':len(train_hashes),'scale_floor':.05,'threshold':threshold,'model':str(new_model),'model_sha256':model_hash,'train_pose_shifts_m':list(train_shifts),'test_pose_shifts_m':list(test_shifts),'training_manifest_sha256':sha(out/'OP006A_Training_Manifest.json'),'features_sha256':sha(out/'OP006A_Training_Features.npz')}
        require(sha(new_model)==model_hash,'New model hash changed');clf=joblib.load(new_model)['pipeline'];classes=list(map(int,clf.classes_))
        print('NEW_SVM_TRAINED: 252 | MODEL_SHA256:',model_hash,flush=True)
        def evaluate(shape,m,folder):
            rows=[];pics=folder.parent/'evaluation';pics.mkdir()
            with mj.Renderer(m,height=height,width=width) as ren:
                for i,shift in enumerate(test_shifts):
                    for j,delta in enumerate(test_yaws):
                        v=pose(m,shift,delta,test_y[j]);rgb,_=capture(m,v,ren);name=f'{i}_{j}'
                        h=hashlib.sha256(rgb.tobytes()).hexdigest();require(h not in train_hashes,'Exact training/test image overlap')
                        Image.fromarray(rgb).save(pics/(name+'_raw.png'))
                        row={'expected':shape,'base_shift_m':shift,'object_yaw_delta_rad':delta,'lateral_m':test_y[j],'raw_pixel_sha256':h,'prediction':'REJECT','confidence':0.,'transport_allowed':False}
                        try:
                            p,c,crop,ys,xs=infer(rgb);crop.save(pics/(name+'_ai.png'));row.update(prediction=p,confidence=c,transport_allowed=eligible(p,c,threshold))
                        except RuntimeError as e:row['error']=str(e)
                        rows.append(row)
            return rows
        rows=[]
        for shape in LABELS:
            m,folder=scenes[shape];rows.extend(evaluate(shape,m,folder));print('CAMERA_EVALUATED:',shape,'20',flush=True)
        require(len(rows)==60 and len({r['raw_pixel_sha256'] for r in rows})==60,'Independent test images not distinct')
        print('TRAIN_TEST_IMAGE_OVERLAP: 0',flush=True)
        accuracy=sum(r['expected']==r['prediction'] for r in rows)/len(rows)
        recall={s:sum(r['expected']==s and r['prediction']==s for r in rows)/20 for s in LABELS};false_go=sum(r['expected']!='cube' and r['transport_allowed'] for r in rows);cube_go=sum(r['expected']=='cube' and r['transport_allowed'] for r in rows)
        # Record before gating so a failed domain assessment is useful and needs no motion.
        report['evaluation']={'count':len(rows),'accuracy':accuracy,'recall':recall,'false_transport':false_go,'cube_eligible':cube_go,'rows':rows,'independent_of_training':True,'train_test_raw_pixel_overlap':0,'note':'Separate static pose grid in same simulated scene, not real-world or independent-scene generalization.'}
        with (out/'OP006A_AI_Evaluation.csv').open('x',newline='',encoding='utf-8') as f:
            w=csv.DictWriter(f,fieldnames=['expected','base_shift_m','object_yaw_delta_rad','lateral_m','raw_pixel_sha256','prediction','confidence','transport_allowed','error']);w.writeheader();w.writerows(rows)
        print(f'NEW_CAMERA_EVALUATION: N={len(rows)} ACCURACY={accuracy:.4f} RECALL={recall} FALSE_TRANSPORT={false_go} CUBE_ELIGIBLE={cube_go}/20',flush=True)
        require(accuracy>=.95 and min(recall.values())>=.95 and false_go==0 and cube_go>=19,'New camera domain gate failed; no physics steps permitted')
        print('NEW_CAMERA_GATE: PASS',flush=True)
        # Negative scenarios: identical stationary camera and same runtime eligibility gate.
        for shape in ('cylinder','sphere'):
            m,folder=scenes[shape];v=mj.MjData(m);mj.mj_resetDataKeyframe(m,v,m.key('mm_pick_home').id);mj.mj_forward(m,v)
            with mj.Renderer(m,height=height,width=width) as ren:
                rgb,_=capture(m,v,ren);p,c,*_=infer(rgb);require(p==shape and not eligible(p,c,threshold),'Negative scenario not rejected')
        print('NONCUBE_INITIAL_REJECTION: 2/2 PASS',flush=True)
        # Real blank-camera rejection with no simulation stepping.
        m,folder=scenes['cube'];v=pose(m,0.,0.,0.);q=int(m.jnt_qposadr[m.joint('mm_object_free').id]);v.qpos[q:q+3]+=[0.,0.,-5.];mj.mj_forward(m,v)
        with mj.Renderer(m,height=height,width=width) as ren:
            blank,_=capture(m,v,ren)
            try:infer(blank)
            except RuntimeError:report['no_object_rejected']=True
            else:raise RuntimeError('Blank scene accepted as object')
        print('NO_OBJECT_REJECTION: PASS',flush=True)
        require(sha(new_model)==model_hash,'New model changed before motion')
        m,folder=scenes['cube'];d=mj.MjData(m);mj.mj_resetDataKeyframe(m,d,m.key('mm_pick_home').id);mj.mj_forward(m,d)
        wheels=[m.actuator('mm_drive_'+n).id for n in WHEELS];wj=[int(m.jnt_dofadr[m.joint('mm_wheel_joint_'+n).id]) for n in WHEELS];aids=[m.actuator(n).id for n in ARM];home=d.ctrl[aids].copy();b=m.body('mm_base').id;vadr=int(m.jnt_dofadr[m.joint('mm_base_free').id]);timestep=float(m.opt.timestep)
        require(.0001<=timestep<=.01 and np.allclose(m.actuator_ctrlrange[wheels],[-1,1]),'Unexpected model limits')
        table=m.geom('mm_pick_table').id;obj=m.geom('mm_object_geom').id;tires={m.geom('mm_tire_'+n).id for n in WHEELS};start=d.xpos[b].copy();warnings=np.asarray(d.warning.number).copy()
        def pair(c):return tuple(sorted((int(c.geom1),int(c.geom2))))
        def tire_floor(g,h):return (g in tires and int(m.geom_bodyid[h])==0 and h!=table) or (h in tires and int(m.geom_bodyid[g])==0 and g!=table)
        prior_contacts={pair(c):float(c.dist) for c in d.contact}
        def speed():return float(np.linalg.norm(d.qvel[vadr:vadr+3]))
        def check():
            require(all(np.isfinite(x).all() for x in (d.qpos,d.qvel,d.qacc,d.ctrl)) and np.array_equal(np.asarray(d.warning.number),warnings),'Invalid state or warning')
            mat=d.xmat[b].reshape(3,3);tilt=math.degrees(math.acos(np.clip(mat[2,2],-1,1)));yaw=abs(math.degrees(math.atan2(mat[1,0],mat[0,0])));require(tilt<=5 and yaw<=8 and speed()<=.14 and np.linalg.norm(d.qvel[vadr+3:vadr+6])<=.6 and max(abs(d.qvel[wj]))<=1.5,'Motion limit exceeded')
            require(abs(float(d.xpos[b,1]-start[1]))<=.035 and -.02<=d.xpos[b,0]-start[0]<=.36 and abs(d.xpos[b,2]-start[2])<=.04,'Workspace limit exceeded')
            for n in JOINTS:
                j=m.joint(n).id;lo,hi=m.jnt_range[j];tol=.003 if 'finger' in n else .025;require(lo-tol<=d.qpos[int(m.jnt_qposadr[j])]<=hi+tol,'Joint range exceeded: '+n)
            for c in d.contact:
                g,h=int(c.geom1),int(c.geom2)
                if {g,h}=={table,obj}:require(c.dist>=-.008,'Object support penetration')
                elif table in (g,h) or obj in (g,h):raise RuntimeError('Unexpected robot/table/object contact')
                elif tire_floor(g,h):require(c.dist>=-.015,'Tire penetration')
                else:
                    require(m.geom_bodyid[g]!=0 and m.geom_bodyid[h]!=0,'Non-wheel floor contact')
                    require(c.dist>=min(-.004,prior_contacts.get(pair(c),0)-.003),'Unexpected deep contact')
        def step(w):
            require(math.isfinite(w) and 0<=w<=.5,'Wheel command rejected');check();d.ctrl[aids]=home;d.ctrl[wheels]=w;mj.mj_step(m,d);report['steps']+=1;mj.mj_forward(m,d);check()
        with mj.Renderer(m,height=height,width=width) as ren, (out/'OP006A_Approach.csv').open('x',newline='',encoding='utf-8') as f:
            writer=csv.writer(f);writer.writerow(['time_s','prediction','confidence','estimated_x_m','estimated_y_m','wheel_command_rad_s','base_x_m','speed_mps'])
            def observe():
                rgb,depth=capture(m,d,ren,True);p,c,crop,ys,xs=infer(rgb);require(eligible(p,c,threshold),'Live AI rejected motion');rel=locate(m,d,depth,ys,xs);require(np.isfinite(rel).all(),'Invalid camera position estimate');return rgb,crop,p,c,rel
            rgb,crop,p,c,rel=observe();Image.fromarray(rgb).save(out/'OP006A_Initial_Camera.png');crop.save(out/'OP006A_Initial_AI.png');require(abs(rel[1]-goal[1])<=.035 and .08<rel[0]-goal[0]<.35,'Initial visual alignment outside envelope')
            print('LIVE_CUBE_GATE: PASS',flush=True)
            for _ in range(math.ceil(2/timestep)):step(0.)
            require(speed()<=.01,'Settle failed');begin=float(d.time);done=False
            for i in range(121):
                rgb,crop,p,c,rel=observe();elapsed=float(d.time)-begin;w=command(float(rel[0]-goal[0]),float(rel[1]-goal[1]),True,elapsed)
                require(w is not None,'Visual approach guard rejected');writer.writerow([float(d.time),p,c,float(rel[0]),float(rel[1]),w,float(d.xpos[b,0]),speed()]);f.flush()
                if w==0:done=True;break
                for _ in range(max(1,round(.10/timestep))):step(w)
            require(done,'Approach timeout')
            for _ in range(math.ceil(1.5/timestep)):step(0.)
            require(speed()<=.01 and np.linalg.norm(d.qvel[vadr+3:vadr+6])<=.05 and max(abs(d.qvel[wj]))<=.15,'Stop failed')
            rgb,crop,p,c,rel=observe();Image.fromarray(rgb).save(out/'OP006A_Final_Camera.png');crop.save(out/'OP006A_Final_AI.png')
            # Evaluation oracle only, after stopping. Never influences the wheel command.
            actual=d.xmat[b].reshape(3,3).T@(d.xpos[m.body('mm_object').id]-d.xpos[b]);err=actual-goal;dist=float(d.xpos[b,0]-start[0])
            report['approach']={'prediction':p,'confidence':c,'travel_m':dist,'actual_pick_error_m':err.tolist(),'estimated_relative_object_m':rel.tolist(),'final_speed_mps':speed(),'final_qpos':d.qpos.tolist(),'final_ctrl':d.ctrl.tolist(),'scene':str(folder/'scene.xml'),'scene_sha256':sha(folder/'scene.xml'),'panda_xml_sha256':sha(folder/'panda.xml')}
            cam=mj.MjvCamera();cam.lookat[:]=d.xpos[b]+[.25,0,.4];cam.distance=2.2;cam.azimuth=135;cam.elevation=-25;ren.update_scene(d,camera=cam);Image.fromarray(ren.render()).save(out/'OP006A_Final_View.png')
            print(f'APPROACH_TRAVEL_M: {dist:.5f} PICK_ERROR_M: {err.tolist()} FINAL_SPEED_MPS: {speed():.8f}',flush=True)
            require(.12<=dist<=.34 and np.linalg.norm(err[:2])<=.035 and abs(err[2])<=.015,'Stopped outside proposed pickup envelope')
        require(sha(new_model)==model_hash,'New model changed during motion');print('AI_APPROACH_AND_STOP: PASS',flush=True);protected();report['source_integrity']='PASS';report['status']='PASS_AI_APPROACH'
    except BaseException as exc:
        report['error']=type(exc).__name__+': '+str(exc);report['fault_latched']=True;print('OP006A_BLOCKED:',report['error'],flush=True)
        if d is not None and wheels:d.ctrl[wheels]=0.
        # Freeze simulation: no additional physics steps after an exception.
        if protected:
            try:protected();report['source_integrity']='PASS'
            except Exception as e:report['source_integrity']='FAIL';report['integrity_error']=str(e)
    finally:
        if d is not None and wheels:d.ctrl[wheels]=0.
        report['post_failure_steps']=0;report['motion_executed']=report['steps']>0
        with (out/'OP006A_Report.json').open('x',encoding='utf-8') as f:json.dump(report,f,indent=2,allow_nan=False)
        print('PROTECTED_INPUTS_RECHECK:',report['source_integrity'],flush=True);print('REPORT_SAVED:',out/'OP006A_Report.json',flush=True);print('PHYSICS_STEPS:',report['steps'],flush=True);print('HARDWARE_INTERFACE_USED: NO',flush=True);print('OP006A_RESULT:',report['status'],flush=True)
    return 0 if report['status']=='PASS_AI_APPROACH' else 1

if __name__=='__main__':
    try:
        require(len(sys.argv)==3 and sys.argv[2]=='SIMULATION_ONLY_CONFIRMED','Explicit simulation-only confirmation required')
        sys.exit(main(Path(sys.argv[1])))
    except Exception as e:
        print('OP006A_BLOCKED:',type(e).__name__,str(e),flush=True);sys.exit(1)
