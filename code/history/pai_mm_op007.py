"""OP007: guarded simulated physical grasp and lift. No hardware I/O.
Restore the OP006A stopped pose as a new trial initial condition only.
No object position writes during the dynamic trial; independent oracle checks only.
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


RUN6='OP006A_20261129_170043_9eedbd'
H6='7f7fbbd66dea3019c9e7fcb48978793b680383cdd58048cfade3e3981b403d05'
FEATURE_HASH='ded91a3dfac0a3b08279d626f2d55e873540c5bc43e6eb8104f38a6983af5288'
MODEL_HASH='e465ff2fb771d7a681da0b663467b049a8c14dc80125095ddeb972cb08aac35f'

def guard(w,stopped,ai,fault):
    return math.isfinite(w) and w==0. and stopped and ai and not fault

def selftest_grasp():
    cases=[(0.,True,True,False,True),(.1,True,True,False,False),
           (-.1,True,True,False,False),(0.,False,True,False,False),
           (0.,True,False,False,False),(0.,True,True,True,False),
           (float('nan'),True,True,False,False),(float('inf'),True,True,False,False)]
    require(all(guard(*c[:4])==c[4] for c in cases),'Guard self-test failed')
    print('OFFLINE_GRASP_GUARDS: 8/8 PASS',flush=True)

def solve_ik(fk,jac,goal,refrot,seed,lo,hi):
    import numpy as np
    v=seed.copy()
    for _ in range(220):
        p,R=fk(v); ep=goal-p
        er=.5*sum((np.cross(R[:,i],refrot[:,i]) for i in range(3)),np.zeros(3))
        if np.linalg.norm(ep)<.00025 and np.linalg.norm(er)<.002:return v.copy()
        jp,jr=jac(p);J=np.vstack((jp,.35*jr));e=np.r_[ep,.35*er]
        dq=J.T@np.linalg.solve(J@J.T+.003**2*np.eye(6),e)
        v=np.clip(v+np.clip(dq,-.08,.08),lo,hi)
    raise RuntimeError('IK did not converge')

def retention_gate(samples,dt):
    import numpy as np
    h=np.asarray(samples,dtype=float)
    require(h.ndim==2 and h.shape[1]==4 and len(h)*dt>=3.-1e-9 and np.isfinite(h).all(),'Invalid hold evidence')
    metrics={'lift_min_m':float(h[:,0].min()),'hold_duration_s':len(h)*dt,
        'height_drift_m':float(np.ptp(h[:,0])),'bilateral_fraction':float(np.mean(np.min(h[:,1:3],axis=1)>.02)),
        'max_center_error_m':float(h[:,3].max())}
    require(metrics['lift_min_m']>=.05 and metrics['height_drift_m']<=.008 and metrics['bilateral_fraction']>=.9 and metrics['max_center_error_m']<=.025,'Lift/retention gate failed')
    return metrics

def main(root):
    require(os.name=='nt' and sys.version_info[:3]==(3,13,2),'Expected Windows Python 3.13.2')
    root=local(root);require(root.name==ROOT_NAME,'Unexpected project root')
    out=local(root/'outputs')/('OP007_'+dt.datetime.now().strftime('%Y%m%d_%H%M%S')+'_'+uuid.uuid4().hex[:6]);out.mkdir()
    report={'operation':'OP007','status':'BLOCKED','steps':0,'hardware_interface_used':False,'training_executed':False,'physical_isolation':'USER_CONFIRMED_NOT_INDEPENDENTLY_VERIFIED','initialization':'OP006A_STOPPED_QPOS_CTRL_RESTORE_ZERO_VELOCITY_NOT_CONTINUOUS_RUN','object_pose_written_during_motion':False,'fault_latched':False,'phases':{},'source_integrity':'NOT_TESTED'}
    d=None;wheels=[];protected=None;phase='PREFLIGHT'
    try:
        r2=root/'logs'/'OP002_Report.json';r3=root/'logs'/'OP003_Report_20261129_161629_90d2e6.json';r5=root/'outputs'/OP5/'OP005_Report.json';r4=root/'outputs'/OP4/'OP004_Report.json';prev=root/'outputs'/RUN6;r6=prev/'OP006A_Report.json'
        for p,h in [(r2,H2),(r3,H3),(r5,H5),(r6,H6)]:require(sha(p)==h,'Prior report hash mismatch: '+p.name)
        prep=json.loads(r2.read_text(encoding='utf-8'));a3=json.loads(r3.read_text(encoding='utf-8'));a5=json.loads(r5.read_text(encoding='utf-8'));a4=json.loads(r4.read_text(encoding='utf-8'));a6=json.loads(r6.read_text(encoding='utf-8'))
        require(a3['status']=='PASS_OFFLINE_REUSE' and a5['status']=='PASS_SIMULATION_MOTION' and a4['status']=='PASS_STATIC_MODEL' and a6['status']=='PASS_AI_APPROACH' and not a6['fault_latched'] and a6['source_integrity']=='PASS','Prior gate failed')
        require(sha(r4)==a5['op004_report_sha256'] and Path(sys.executable)==Path(prep['python_executable']),'Prior report or Python mismatch')
        e=a6['evaluation'];require(e['count']==60 and e['accuracy']>=.95 and min(e['recall'].values())>=.95 and e['false_transport']==0 and e['cube_eligible']>=19 and e['train_test_raw_pixel_overlap']==0 and a6['no_object_rejected'],'AI evaluation gate failed')
        a=a6['approach'];require(a['prediction']=='cube' and a['confidence']>=.8 and a['final_speed_mps']<=.01,'Prior stop gate failed')
        folder=local(prev/'cube'/'scene_copy');scene=folder/'scene.xml';require(Path(a['scene'])==scene,'Scene path mismatch')
        original=prep['panda_asset_inventory'];inv=dict(original);inv.update({'scene.xml':a['scene_sha256'],'panda.xml':a['panda_xml_sha256']})
        model=prev/'mm_threeclass_svm_r1.joblib';source=root/'baseline'/'ai_hand'/'project_code'/'stage5'/'code'/'stage5_ai_camera_v2.py'
        require(a6['training']['model_sha256']==MODEL_HASH and Path(a6['training']['model'])==model,'Model reference mismatch')
        def protected():
            for p,h in [(r2,H2),(r3,H3),(r5,H5),(r4,a5['op004_report_sha256']),(r6,H6),(model,MODEL_HASH),(source,FEATURE_HASH)]:require(sha(p)==h,'Protected file changed: '+str(p))
            inventory(folder,inv);inventory(root/'outputs'/OP4/'scene_copy',a4['model_inventory']);inventory(root/'assets'/'mujoco_menagerie'/'franka_emika_panda',original)
            for n,k in [('PAI_ThreeRuns_GitHub_READY_83188_20261031.zip','mobile_robot'),('PAI_OP015_Public_GitHub_Code_And_Models.zip','ai_hand'),('PAI_OP015_Private_Run_Evidence.zip','private_evidence')]:
                h=prep['archive_checks'][k]['sha256'];require(sha(root/'baseline'/'archives'/n)==h and sha(root.parent/n)==h,'Archive changed: '+n)
            for k in ('mobile_robot','ai_hand'):inventory(root/'baseline'/k,prep['archive_checks'][k]['extracted_inventory'])
            require(sha(Path(sys.executable).parent.parent/'pyvenv.cfg')==prep['venv_config_sha256'],'Shared Python config changed')
        protected();print('PROTECTED_INPUTS: PASS',flush=True);selftest_grasp()
        import numpy as np
        import mujoco as mj
        import joblib
        from scipy.ndimage import label as cc_label
        from PIL import Image
        from sklearn.pipeline import Pipeline
        from sklearn.preprocessing import StandardScaler
        from sklearn.svm import SVC
        require(mj.__version__=='3.14.0','Wrong MuJoCo version')
        for n in ('scene.xml','panda.xml'):
            for el in ET.parse(folder/n).iter():
                require(el.tag not in ('plugin','extension'),'Plugin prohibited')
                if el.tag=='include':require(n=='scene.xml' and el.get('file')=='panda.xml','Unexpected include')
                elif 'file' in el.attrib:
                    p=Path(el.get('file'));require(not p.is_absolute() and '..' not in p.parts,'Unsafe asset path')
        nodes=[n for n in ast.parse(source.read_bytes()).body if isinstance(n,ast.FunctionDef) and n.name in ('check','features')]
        require(len(nodes)==2 and all(not n.decorator_list for n in nodes),'Feature source unexpected')
        ns={'math':math};exec(compile(ast.Module(body=nodes,type_ignores=[]),str(source),'exec'),ns);features=ns['features']
        bundle=joblib.load(model);clf=bundle['pipeline'];threshold=float(bundle['confidence_threshold']);classes=list(map(int,clf.classes_))
        require(tuple(bundle['labels'])==LABELS and bundle['input_kind']=='RGB image pixels' and threshold==.8 and type(clf) is Pipeline and [type(s) for _,s in clf.steps]==[StandardScaler,SVC] and clf.n_features_in_==1672 and classes==[0,1,2] and bundle['training_operation']=='OP006A' and bundle['feature_source_sha256']==FEATURE_HASH,'Unexpected model metadata')
        width,height=640,480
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
        m=mj.MjModel.from_xml_path(str(scene));d=mj.MjData(m)
        require((m.nq,m.nv,m.nu)==(27,25,12),'Unexpected model dimensions')
        m0=mj.MjModel.from_xml_path(str(root/'outputs'/OP4/'scene_copy'/'scene.xml'));require(m.neq==m0.neq,'Unexpected equality constraint')
        objbody=m.body('mm_object').id;obj=m.geom('mm_object_geom').id;table=m.geom('mm_pick_table').id
        oj=m.joint('mm_object_free').id;require(int(m.jnt_type[oj])==int(mj.mjtJoint.mjJNT_FREE) and int(m.jnt_bodyid[oj])==objbody and int(m.body_jntnum[objbody])==1,'Object not free')
        require(all(int(m.eq_obj1id[i])!=objbody and int(m.eq_obj2id[i])!=objbody for i in range(m.neq) if int(m.eq_type[i]) in (int(mj.mjtEq.mjEQ_CONNECT),int(mj.mjtEq.mjEQ_WELD))), 'Object attachment exists')
        wheels=[m.actuator('mm_drive_'+n).id for n in WHEELS];wj=[int(m.jnt_dofadr[m.joint('mm_wheel_joint_'+n).id]) for n in WHEELS];aids=[m.actuator(n).id for n in ARM];jids=[m.joint(n).id for n in JOINTS];qa=[int(m.jnt_qposadr[j]) for j in jids];ja=[int(m.jnt_dofadr[j]) for j in jids]
        base=m.body('mm_base').id;hand=m.body('hand').id;vadr=int(m.jnt_dofadr[m.joint('mm_base_free').id]);timestep=float(m.opt.timestep);require(.0001<=timestep<=.01,'Unexpected step size')
        fingers=[m.body(n).id for n in ('left_finger','right_finger')];pads=[]
        for b in fingers:
            gs=[g for g in range(m.ngeom) if m.geom_bodyid[g]==b and m.geom_type[g]==mj.mjtGeom.mjGEOM_BOX and m.geom_contype[g]!=0];require(gs,'Finger pad missing');pads.append(max(gs,key=lambda g:np.prod(m.geom_size[g])))
        tires={m.geom('mm_tire_'+n).id for n in WHEELS};require(np.allclose(m.actuator_ctrlrange[wheels],[-1,1]) and np.allclose(m.actuator_ctrlrange[aids[-1]],[0,255]),'Unexpected actuator limits')
        # Restore only once, before motion. Prior OP006A was stopped; full state was not saved.
        d.qpos[:]=a['final_qpos'];d.qvel[:]=0.;d.ctrl[:]=a['final_ctrl'];require(np.all(d.ctrl[wheels]==0) and d.ctrl[aids[-1]]==255,'Invalid stopped control state');mj.mj_forward(m,d)
        require(np.isfinite(d.qpos).all() and np.isfinite(d.qvel).all(),'Invalid initial state')
        report['scene_sha256']=sha(scene);report['model_sha256']=sha(model);report['op006a_report_sha256']=H6
        start=d.xpos[base].copy();warnings=np.asarray(d.warning.number).copy();existing={tuple(sorted((int(c.geom1),int(c.geom2)))):float(c.dist) for c in d.contact}
        def stopped(v):return np.linalg.norm(v.qvel[vadr:vadr+3])<=.01 and np.linalg.norm(v.qvel[vadr+3:vadr+6])<=.05 and max(abs(v.qvel[wj]))<=.15
        def center(v):return np.mean(v.geom_xpos[pads],axis=0)
        def forces(v):
            normals=[0.,0.]
            for i,c in enumerate(v.contact):
                g,h=int(c.geom1),int(c.geom2)
                if obj not in (g,h):continue
                b=int(m.geom_bodyid[h if g==obj else g])
                if b in fingers:
                    force=np.zeros(6);mj.mj_contactForce(m,v,i,force);normals[fingers.index(b)]+=max(0.,float(force[0]))
            return normals
        def contacts(v,allow):
            for c in v.contact:
                g,h=int(c.geom1),int(c.geom2);p={g,h};b1,b2=int(m.geom_bodyid[g]),int(m.geom_bodyid[h]);dist=float(c.dist)
                if p=={table,obj}:require(dist>=-.008,'Object support penetration')
                elif table in p:raise RuntimeError('Unexpected robot/table contact')
                elif obj in p:
                    other=b2 if g==obj else b1
                    require(allow and other in fingers and dist>=-.008,'Unexpected object contact')
                elif (g in tires and b2==0) or (h in tires and b1==0):require(dist>=-.015,'Tire penetration')
                else:
                    require(b1!=0 and b2!=0,'Non-wheel floor contact')
                    require(dist>=min(-.004,existing.get(tuple(sorted((g,h))),0.)-.003),'Unexpected deep self contact')
        def check(allow):
            require(all(np.isfinite(x).all() for x in (d.qpos,d.qvel,d.qacc,d.ctrl)) and np.array_equal(np.asarray(d.warning.number),warnings),'Invalid state or warning')
            mat=d.xmat[base].reshape(3,3);tilt=math.degrees(math.acos(np.clip(mat[2,2],-1,1)))
            require(tilt<=5 and stopped(d) and np.linalg.norm(d.xpos[base,:2]-start[:2])<=.02 and abs(d.xpos[base,2]-start[2])<=.04,'Base stability or stop interlock failed')
            require(np.all(d.ctrl[wheels]==0) and max(abs(d.qvel[ja[:7]]))<=2.0,'Wheel/arm velocity limit')
            for i,j in enumerate(jids):
                lo,hi=m.jnt_range[j];tol=.003 if i>=7 else .025;require(lo-tol<=d.qpos[qa[i]]<=hi+tol,'Joint range exceeded: '+JOINTS[i])
            require(abs(d.qpos[qa[-1]]-d.qpos[qa[-2]])<=.008,'Finger asymmetry')
            contacts(d,allow)
        ai=False;last_arm=d.ctrl[aids[:7]].copy();last_grip=255.;hold=[]
        def observe(ren,label):
            rgb,depth=capture(m,d,ren,True);p,c,crop,ys,xs=infer(rgb);require(eligible(p,c,threshold),'Live AI rejected grasp');rel=locate(m,d,depth,ys,xs);require(np.isfinite(rel).all(),'Invalid object estimate')
            Image.fromarray(rgb).save(out/(label+'_Camera.png'));crop.save(out/(label+'_AI.png'));return p,c,rel
        # AI gate before any dynamic steps; settle and reobserve before arm descent.
        with mj.Renderer(m,height=height,width=width) as ren,(out/'OP007_Motion.csv').open('x',newline='',encoding='utf-8') as f:
            writer=csv.writer(f);writer.writerow(['phase','time_s','object_x','object_y','object_z','grip_x','grip_y','grip_z','left_force_n','right_force_n','base_drift_m','base_speed_mps','grip_command'])
            p,c,rel=observe(ren,'Initial');ai=True;report['initial_ai']={'prediction':p,'confidence':c,'relative_m':rel.tolist()};print('LIVE_CUBE_GATE: PASS',flush=True)
            lo=np.maximum(m.jnt_range[jids[:7],0],m.actuator_ctrlrange[aids[:7],0])+.01;hi=np.minimum(m.jnt_range[jids[:7],1],m.actuator_ctrlrange[aids[:7],1])-.01
            z0=None
            def step(cmd,g,allow):
                nonlocal last_arm,last_grip
                require(guard(0.,stopped(d),ai,report['fault_latched']),'Arm motion interlock rejected');check(allow)
                require(np.isfinite(cmd).all() and np.all(cmd>=lo) and np.all(cmd<=hi) and math.isfinite(g) and 0<=g<=255,'Invalid arm/gripper command')
                d.ctrl[wheels]=0.;d.ctrl[aids[:7]]=cmd;d.ctrl[aids[-1]]=g;last_arm=cmd.copy();last_grip=g
                mj.mj_step(m,d);report['steps']+=1;mj.mj_forward(m,d);check(allow)
                require(np.max(abs(d.qpos[qa[:7]]-cmd))<=.15,'Arm tracking error')
            def run(name,seconds,armfn,gripfn,allow,keep=False):
                nonlocal phase
                phase=name;n=math.ceil(seconds/timestep);stride=max(1,round(.05/timestep))
                for k in range(n):
                    u=(k+1)/n;s=u*u*(3-2*u);cmd=armfn(s);g=float(gripfn(s));step(cmd,g,allow)
                    l,r=forces(d);xyz=d.xpos[objbody].copy();grip=center(d);err=float(np.linalg.norm(xyz-grip))
                    if name in ('LIFT','HOLD_LIFT'):
                        require(err<=.025 and xyz[2]>=z0-.004,'Object slipped or dropped')
                    if keep:hold.append((float(xyz[2]-z0),l,r,err))
                    if k%stride==0 or k==n-1:writer.writerow([name,float(d.time),*xyz,*grip,l,r,float(np.linalg.norm(d.xpos[base,:2]-start[:2])),float(np.linalg.norm(d.qvel[vadr:vadr+3])),g])
                f.flush();report['phases'][name]={'status':'PASS','object_xyz_m':d.xpos[objbody].tolist(),'finger_force_n':forces(d)}
                cam=mj.MjvCamera();cam.lookat[:]=d.xpos[base]+[.30,0,.46];cam.distance=1.8;cam.azimuth=135;cam.elevation=-25;ren.update_scene(d,camera=cam);Image.fromarray(ren.render()).save(out/(name+'.png'))
                print('PHASE_END:',name,'OBJECT_Z_M:',float(d.xpos[objbody,2]),'FINGER_FORCE_N:',forces(d),flush=True)
            home=d.ctrl[aids[:7]].copy();run('SETTLE',1.,lambda s:home,lambda s:255.,False)
            require(stopped(d),'Settle stop failed');p,c,rel=observe(ren,'Stopped');report['stopped_ai']={'prediction':p,'confidence':c,'relative_m':rel.tolist()}
            # Estimate from RGB-D only. Simulator truth is reserved for independent safety checks.
            goal=d.xpos[base]+d.xmat[base].reshape(3,3)@rel
            z0=float(d.xpos[objbody,2]);require(any({int(c.geom1),int(c.geom2)}=={obj,table} for c in d.contact),'Object not settled on table')
            refrot=d.xmat[hand].reshape(3,3).copy();start_grip=center(d);require(refrot[2,2]<-.97 and .04<=start_grip[2]-goal[2]<=.12 and np.linalg.norm((goal-start_grip)[:2])<=.035,'Visual grasp target outside envelope')
            qseed=d.qpos[qa[:7]].copy();frozen=d.qpos.copy();kin=mj.MjData(m);kin.qpos[:]=frozen;kin.ctrl[:]=d.ctrl;mj.mj_forward(m,kin)
            # Pad center is fixed in the hand frame at the open symmetric finger pose.
            offset=refrot.T@(start_grip-d.xpos[hand])
            def fk(q):
                kin.qpos[:]=frozen;kin.qpos[qa[:7]]=q;mj.mj_forward(m,kin);R=kin.xmat[hand].reshape(3,3).copy();return kin.xpos[hand]+R@offset,R
            def jac(point):
                jp=np.zeros((3,m.nv));jr=np.zeros_like(jp);mj.mj_jac(m,kin,jp,jr,point,hand);return jp[:,ja[:7]],jr[:,ja[:7]]
            path=[qseed.copy()]
            for s in np.linspace(0,1,31)[1:]:path.append(solve_ik(fk,jac,start_grip+s*(goal-start_grip),refrot,path[-1],lo,hi))
            path=np.asarray(path);require(np.max(np.abs(np.diff(path,axis=0)))<=.15,'IK waypoint jump')
            for q in path:
                fk(q);contacts(kin,False)
            print('IK_AND_OPEN_TRAJECTORY: PASS | WAYPOINTS:',len(path),flush=True)
            report['grasp_target_world_m']=goal.tolist();report['ik_waypoints']=path.tolist()
            def ramp(s,reverse=False):
                t=(1-s if reverse else s)*(len(path)-1);j=min(int(t),len(path)-2);u=t-j;return path[j]*(1-u)+path[j+1]*u
            run('APPROACH',3.,ramp,lambda s:255.,False)
            run('ALIGN',.7,lambda s:path[-1],lambda s:255.,False)
            # Oracle check cannot select or adjust target; it can only veto motion.
            err=float(np.linalg.norm(d.xpos[objbody]-center(d)));report['alignment_error_m']=err;require(err<=.012,'Independent gripper alignment gate failed')
            print('GRASP_ALIGNMENT: PASS | ERROR_M:',err,flush=True)
            run('CLOSE',2.,lambda s:path[-1],lambda s:255*(1-s),True)
            run('GRASP_HOLD',.6,lambda s:path[-1],lambda s:0.,True)
            require(min(forces(d))>.02,'Bilateral grasp missing; lift blocked');print('BILATERAL_GRASP_CONTACT: PASS',flush=True)
            run('LIFT',3.,lambda s:ramp(s,True),lambda s:0.,True)
            run('HOLD_LIFT',3.,lambda s:path[0],lambda s:0.,True,True)
            report['retention']=retention_gate(hold,timestep);require(min(forces(d))>.02 and stopped(d),'Final retention/stop failed')
            report['base_drift_m']=float(np.linalg.norm(d.xpos[base,:2]-start[:2]));report['final_qpos']=d.qpos.tolist();report['final_qvel']=d.qvel.tolist();report['final_ctrl']=d.ctrl.tolist();report['final_act']=d.act.tolist();report['final_time_s']=float(d.time);report['object_initial_z_m']=z0;report['final_object_xyz_m']=d.xpos[objbody].tolist();report['scene']=str(scene)
            print('LIFT_RETENTION_GATE: PASS',json.dumps(report['retention']),flush=True)
            print('FINAL_STOP: PASS',flush=True)
        protected();report['source_integrity']='PASS';report['status']='PASS_PHYSICAL_GRASP_LIFT'
    except BaseException as exc:
        report['fault_latched']=True;report['error']=type(exc).__name__+': '+str(exc);report['failed_phase']=phase;print('OP007_BLOCKED:',report['error'],flush=True)
        if protected:
            try:protected();report['source_integrity']='PASS'
            except Exception as e:report['source_integrity']='FAIL';report['integrity_error']=str(e)
    finally:
        if d is not None and wheels:d.ctrl[wheels]=0.
        # Do not step after completion or fault; simulator process ends without commanding hardware.
        report['post_failure_steps']=0;report['motion_executed']=report['steps']>0
        with (out/'OP007_Report.json').open('x',encoding='utf-8') as f:json.dump(report,f,indent=2,allow_nan=False)
        print('PROTECTED_INPUTS_RECHECK:',report['source_integrity'],flush=True);print('REPORT_SAVED:',out/'OP007_Report.json',flush=True);print('PHYSICS_STEPS:',report['steps'],flush=True);print('HARDWARE_INTERFACE_USED: NO',flush=True);print('OP007_RESULT:',report['status'],flush=True)
    return 0 if report['status']=='PASS_PHYSICAL_GRASP_LIFT' else 1

if __name__=='__main__':
    try:
        require(len(sys.argv)==3 and sys.argv[2]=='SIMULATION_ONLY_CONFIRMED','Explicit simulation-only confirmation required');sys.exit(main(Path(sys.argv[1])))
    except Exception as e:
        print('OP007_BLOCKED:',type(e).__name__,str(e),flush=True);sys.exit(1)
