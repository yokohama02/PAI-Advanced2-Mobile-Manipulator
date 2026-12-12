"""OP005: bounded, simulation-only mobile Panda motion test; no hardware API."""
import csv
import datetime as dt
import hashlib
import json
import math
import os
from pathlib import Path
import stat
import sys
import uuid
import xml.etree.ElementTree as ET

ROOT_NAME = 'PAI_MobileManipulation_2026_20261129_160746_b0974b'
OP004_RUN = 'OP004_20261129_162551_f03243'
REPORT_HASH = 'e4615528c7f1e7fe38498843434b85be56d7969b8e66a6370af50b09fbc45c60'
WHEELS = ('fl', 'fr', 'rl', 'rr')
ARM_JOINTS = tuple(f'joint{i}' for i in range(1, 8)) + ('finger_joint1', 'finger_joint2')
ARM_ACTUATORS = tuple(f'actuator{i}' for i in range(1, 9))
def require(ok, message):
    if not ok:
        raise RuntimeError(message)

def local(p):
    p = Path(p).absolute()
    for x in (p, *p.parents):
        st = x.lstat()
        require(not stat.S_ISLNK(st.st_mode) and not getattr(st, 'st_reparse_tag', 0)
                and not getattr(st, 'st_file_attributes', 0) & 0x401400,
                f'Linked or offline path: {x}')
        if getattr(st, 'st_file_attributes', 0) & 0x40000:
            raise RuntimeError(f'Ambiguous attribute on project asset: {x}')
    return p

def digest(p):
    with local(p).open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()

def verify_inventory(root, expected):
    for name, sha in expected.items():
        rel = Path(name)
        require(not rel.is_absolute() and '..' not in rel.parts, 'Unsafe inventory path')
        require(digest(root / rel) == sha, f'Asset hash mismatch: {name}')

def guard(wheel, arm_move, stopped, fault):
    if fault or not math.isfinite(wheel) or abs(wheel) > .5:
        return False
    if arm_move and (abs(wheel) > 1e-12 or not stopped):
        return False
    return True


def guard_selftest():
    cases = [(0,False,True,False,True),(.5,False,False,False,True),(.51,False,True,False,False),
             (float('nan'),False,True,False,False),(0,True,True,False,True),
             (.1,True,True,False,False),(0,True,False,False,False),(0,False,True,True,False)]
    require(all(guard(*c[:4])==c[4] for c in cases),'Offline guard selftest failed')
    return len(cases)


def main(root):
    require(os.name=='nt' and sys.version_info[:3]==(3,13,2),'Expected Windows Python 3.13.2')
    root=local(root); require(root.name==ROOT_NAME,'Unexpected project root')
    rp=root/'logs'/'OP002_Report.json'; require(digest(rp)==REPORT_HASH,'OP002 report hash mismatch')
    prev=json.loads(rp.read_text(encoding='utf-8'))
    require(prev['status']=='PASS_STATIC_PREPARATION' and Path(prev['project_root'])==root,'OP002 gate failed')
    require(Path(sys.executable)==Path(prev['python_executable']),'Unexpected Python')
    op4=root/'outputs'/OP004_RUN/'OP004_Report.json'; op4_sha=digest(op4)
    r4=json.loads(op4.read_text(encoding='utf-8'))
    scene=root/'outputs'/OP004_RUN/'scene_copy'/'scene.xml'; scene_folder=scene.parent
    require(r4['status']=='PASS_STATIC_MODEL' and r4['physics_steps']==0 and not r4['motion_executed'] and Path(r4['scene'])==scene,'OP004 gate failed')
    inv=r4['model_inventory']; original=prev['panda_asset_inventory']
    require(set(inv)==set(original),'Unexpected model inventory')
    require(all(inv[k]==v for k,v in original.items() if k not in ('scene.xml','panda.xml')),'Unexpected model asset change')
    require(inv['scene.xml']==r4['scene_sha256'] and inv['panda.xml']==r4['panda_xml_sha256'],'OP004 manifest mismatch')
    def protected():
        require(digest(rp)==REPORT_HASH and digest(op4)==op4_sha,'Gate report changed')
        verify_inventory(root/'assets'/'mujoco_menagerie'/'franka_emika_panda',original)
        verify_inventory(scene_folder,inv)
        for name,key in [('PAI_ThreeRuns_GitHub_READY_83188_20261031.zip','mobile_robot'),('PAI_OP015_Public_GitHub_Code_And_Models.zip','ai_hand'),('PAI_OP015_Private_Run_Evidence.zip','private_evidence')]:
            sha=prev['archive_checks'][key]['sha256']
            require(digest(root/'baseline'/'archives'/name)==sha and digest(root.parent/name)==sha,'Archive changed: '+name)
        for k in ('mobile_robot','ai_hand'):
            verify_inventory(root/'baseline'/k,prev['archive_checks'][k]['extracted_inventory'])
        require(digest(Path(sys.executable).parent.parent/'pyvenv.cfg')==prev['venv_config_sha256'],'Shared environment config changed')
    protected(); print('PROTECTED_INPUTS: PASS',flush=True)
    # Only the two approved local XML files are compiled. No plugins or external includes.
    for xml in (scene,scene_folder/'panda.xml'):
        tree=ET.parse(xml)
        require(not any(el.tag in ('plugin','extension') for el in tree.iter()),'Plugin/extension not permitted')
        for el in tree.iter('include'):
            require(xml==scene and el.get('file')=='panda.xml','Unexpected include')
        for el in tree.iter():
            if el.tag!='include' and 'file' in el.attrib:
                p=Path(el.attrib['file']); require(not p.is_absolute() and '..' not in p.parts,'Unsafe asset path')
    print('SIMULATION_ONLY_CODE_PATH: PASS',flush=True)
    print('OFFLINE_GUARDS: %d/8 PASS'%guard_selftest(),flush=True)
    import numpy as np
    import mujoco as mj
    require(mj.__version__=='3.14.0','Unexpected MuJoCo version')
    out=local(root/'outputs')/('OP005_'+dt.datetime.now().strftime('%Y%m%d_%H%M%S')+'_'+uuid.uuid4().hex[:6]); out.mkdir(exist_ok=False)
    result={'operation':'OP005','status':'BLOCKED','op004_report_sha256':op4_sha,'scene_sha256':inv['scene.xml'],'physical_isolation':'USER_CONFIRMED_NOT_INDEPENDENTLY_VERIFIED','hardware_interface_used':False,'training_executed':False,'steps':0,'phases':{},'renderer':'NOT_TESTED','fault_latched':False,'source_integrity':'NOT_TESTED'}
    d=None; m=None; wheels=[]; last_arm=None; fault=False
    try:
        m=mj.MjModel.from_xml_path(str(scene)); d=mj.MjData(m)
        require((m.nq,m.nv,m.nu)==(20,19,12),'Unexpected model dimensions')
        mj.mj_resetDataKeyframe(m,d,m.key('mm_home').id); mj.mj_forward(m,d)
        require(np.allclose(d.qpos,r4['home_qpos'],atol=1e-10) and np.allclose(d.ctrl,r4['home_ctrl'],atol=1e-10),'Home state differs from OP004')
        timestep=float(m.opt.timestep); require(.0001<=timestep<=.01,'Unexpected timestep')
        base=m.body('mm_base').id; free=m.joint('mm_base_free').id; vadr=int(m.jnt_dofadr[free])
        wheels=[m.actuator('mm_drive_'+n).id for n in WHEELS]
        wheel_joints=[m.joint('mm_wheel_joint_'+n).id for n in WHEELS]
        tires={m.geom('mm_tire_'+n).id for n in WHEELS}
        aids=[m.actuator(n).id for n in ARM_ACTUATORS]; jids=[m.joint(n).id for n in ARM_JOINTS]
        qadr=[int(m.jnt_qposadr[j]) for j in jids]; jvadr=[int(m.jnt_dofadr[j]) for j in jids]
        home=d.ctrl[aids].copy(); last_arm=home.copy(); qhome=d.qpos[qadr].copy()
        require(all(bool(m.actuator_ctrllimited[a]) for a in wheels) and np.allclose(m.actuator_ctrlrange[wheels],[-1,1]),'Wheel control range changed')
        require(all(bool(m.actuator_forcelimited[a]) for a in wheels) and np.allclose(m.actuator_forcerange[wheels],[-12,12]),'Wheel force limits changed')
        require(all(int(m.actuator_trnid[a,0])==j for a,j in zip(wheels,wheel_joints)),'Wheel mapping changed')
        start=d.xpos[base].copy(); initial_warn=np.asarray(d.warning.number).copy()
        def ground(g): return int(m.geom_bodyid[g])==0
        def pair(c): return tuple(sorted((int(c.geom1),int(c.geom2))))
        def tire_ground(c):
            g,h=int(c.geom1),int(c.geom2)
            return (g in tires and ground(h)) or (h in tires and ground(g))
        existing={pair(c):float(c.dist) for c in d.contact if not tire_ground(c)}
        peak={'tilt_deg':0.,'speed_mps':0.,'wheel_rad_s':0.,'arm_rad_s':0.}
        def metrics():
            mat=d.xmat[base].reshape(3,3); tilt=math.degrees(math.acos(max(-1.,min(1.,float(mat[2,2])))))
            speed=float(np.linalg.norm(d.qvel[vadr:vadr+3])); ang=float(np.linalg.norm(d.qvel[vadr+3:vadr+6]))
            yaw=math.degrees(math.atan2(float(mat[1,0]),float(mat[0,0])))
            return tilt,speed,ang,yaw
        def is_stopped():
            _,s,a,_=metrics()
            return s<=.01 and a<=.05 and max(abs(float(d.qvel[int(m.jnt_dofadr[j])])) for j in wheel_joints)<=.15
        def check():
            require(all(np.all(np.isfinite(x)) for x in (d.qpos,d.qvel,d.qacc,d.ctrl)), 'Nonfinite simulation state')
            require(np.array_equal(np.asarray(d.warning.number),initial_warn),'MuJoCo warning count increased')
            tilt,speed,ang,yaw=metrics(); peak['tilt_deg']=max(peak['tilt_deg'],tilt); peak['speed_mps']=max(peak['speed_mps'],speed)
            ws=max(abs(float(d.qvel[int(m.jnt_dofadr[j])])) for j in wheel_joints); armv=max(abs(float(d.qvel[k])) for k in jvadr[:7]); peak['wheel_rad_s']=max(peak['wheel_rad_s'],ws); peak['arm_rad_s']=max(peak['arm_rad_s'],armv)
            require(tilt<=5 and speed<=.14 and ang<=.6 and ws<=1.5 and armv<=2.0,'Velocity or tilt limit exceeded')
            require(float(np.linalg.norm(d.xpos[base,:2]-start[:2]))<=.35 and abs(float(d.xpos[base,2]-start[2]))<=.04,'Base workspace/height limit exceeded')
            require(abs(yaw)<=8,'Unexpected yaw')
            for i,j in enumerate(jids):
                lo,hi=m.jnt_range[j]; tol=.003 if i>=7 else .025
                require(lo-tol<=d.qpos[qadr[i]]<=hi+tol,'Joint limit exceeded: '+ARM_JOINTS[i])
            for c in d.contact:
                g,h=int(c.geom1),int(c.geom2)
                if tire_ground(c):
                    require(float(c.dist)>=-.015,'Wheel-ground excessive penetration')
                else:
                    require(not (ground(g) or ground(h)),'Unexpected non-wheel ground contact')
                    require(float(c.dist)>=min(-.004,existing.get(pair(c),0.)-.003),'Unexpected deep contact')
        def contacts():
            return len({g for c in d.contact if tire_ground(c) for g in (int(c.geom1),int(c.geom2)) if g in tires})
        def row(writer,phase):
            tilt,speed,ang,yaw=metrics()
            writer.writerow([phase,float(d.time),*map(float,d.xpos[base]),tilt,speed,ang,yaw,contacts(),float(d.qpos[qadr[0]]),float(d.ctrl[wheels[0]])])
        check()
        with (out/'OP005_Motion.csv').open('x',newline='',encoding='utf-8') as f:
            writer=csv.writer(f); writer.writerow(['phase','time_s','x_m','y_m','z_m','tilt_deg','speed_mps','angular_rad_s','yaw_deg','grounded_wheels','joint1_rad','wheel_command_rad_s'])
            def phase(name,seconds,wheel_fn,arm_fn=None):
                nonlocal last_arm
                steps=math.ceil(seconds/timestep); stride=max(1,round(.05/timestep)); last_arm=home.copy()
                for k in range(steps):
                    check(); w=float(wheel_fn(k*timestep)); arm=home.copy() if arm_fn is None else arm_fn(k*timestep)
                    moving_arm=arm_fn is not None
                    require(guard(w,moving_arm,is_stopped(),fault),'Motion interlock rejected: '+name)
                    require(np.all(np.isfinite(arm)) and np.all(arm>=m.actuator_ctrlrange[aids,0]-1e-8) and np.all(arm<=m.actuator_ctrlrange[aids,1]+1e-8),'Arm command out of range')
                    d.ctrl[aids]=arm; last_arm=arm.copy(); d.ctrl[wheels]=w
                    mj.mj_step(m,d); result['steps']+=1; mj.mj_forward(m,d); check()
                    if k%stride==0 or k==steps-1: row(writer,name)
                f.flush()
            phase('SETTLE',2.,lambda t:0.)
            require(is_stopped() and contacts()>=3 and float(np.linalg.norm(d.xpos[base,:2]-start[:2]))<=.02,'Static settle failed')
            p0=d.xpos[base].copy(); settled_q=d.qpos[qadr].copy()
            result['phases']['settle']={'status':'PASS','grounded_wheels':contacts(),'base_drift_m':float(np.linalg.norm(p0[:2]-start[:2]))}
            print('STATIC_SETTLE: PASS',flush=True)
            phase('DRIVE',3.,lambda t:min(.5,.5*t/.6))
            moved=d.xpos[base].copy()-p0
            require(.06<=moved[0]<=.22 and abs(moved[1])<=.035,'Forward motion distance/direction failed: '+str(moved.tolist()))
            result['phases']['drive']={'status':'PASS','forward_m':float(moved[0]),'lateral_m':float(moved[1])}
            print('LOW_SPEED_FORWARD: PASS | DISTANCE_M: %.4f'%moved[0],flush=True)
            brake_start=d.xpos[base].copy(); phase('BRAKE',2.,lambda t:0.)
            brake_drift=float(np.linalg.norm(d.xpos[base,:2]-brake_start[:2])); require(is_stopped() and brake_drift<=.05,'Stopping failed')
            result['phases']['stop']={'status':'PASS','brake_distance_m':brake_drift,'final_speed_mps':metrics()[1]}
            print('WHEEL_STOP: PASS | BRAKE_DISTANCE_M: %.4f'%brake_drift,flush=True)
            stopped_pos=d.xpos[base].copy(); q0=float(d.qpos[qadr[0]])
            target=home.copy(); target[0]+=.06
            require(target[0]<=m.actuator_ctrlrange[aids[0],1],'Arm target exceeds range')
            phase('ARM_SMALL_MOVE',1.5,lambda t:0.,lambda t:home+(target-home)*min(1.,t/.8))
            q1=float(d.qpos[qadr[0]]); require(.025<=q1-q0<=.10,'Joint1 motion not verified')
            phase('ARM_RETURN',1.5,lambda t:0.,lambda t:target+(home-target)*min(1.,t/.8))
            phase('FINAL_HOLD',1.,lambda t:0.)
            drift=float(np.linalg.norm(d.xpos[base,:2]-stopped_pos[:2])); return_error=abs(float(d.qpos[qadr[0]])-q0)
            require(is_stopped() and drift<=.02 and return_error<=.03 and np.max(np.abs(d.qpos[qadr[:7]]-settled_q[:7]))<=.12,'Arm return or base stability failed')
            result['phases']['arm']={'status':'PASS','joint1_delta_rad':q1-q0,'return_error_rad':return_error,'base_drift_m':drift}
            print('ARM_SMALL_MOTION_AND_RETURN: PASS',flush=True)
            print('FINAL_STOP: PASS',flush=True)
        result['peaks']=peak
        # Rendering is a separate evidence check; no further motion is commanded.
        try:
            from PIL import Image
            cam=mj.MjvCamera(); cam.lookat[:]=d.xpos[base]+np.array([0.,0.,.45]); cam.distance=2.; cam.azimuth=135.; cam.elevation=-25.
            with mj.Renderer(m,height=360,width=480) as renderer:
                renderer.update_scene(d,camera=cam); Image.fromarray(renderer.render()).save(out/'OP005_Final_View.png')
                renderer.update_scene(d,camera='mm_front_camera'); Image.fromarray(renderer.render()).save(out/'OP005_Front_Camera.png')
            result['renderer']='PASS'; print('RENDERER_EVIDENCE: PASS',flush=True)
        except Exception as exc:
            result['renderer']='REVIEW_REQUIRED'; result['renderer_error']=str(exc); print('RENDERER_EVIDENCE: REVIEW_REQUIRED | '+str(exc),flush=True)
        protected(); result['source_integrity']='PASS'; print('PROTECTED_INPUTS_RECHECK: PASS',flush=True)
        result['status']='PASS_SIMULATION_MOTION' if result['renderer']=='PASS' else 'PASS_MOTION_RENDER_REVIEW'
    except BaseException as exc:
        fault=True; result['fault_latched']=True; result['error']=f'{type(exc).__name__}: {exc}'
        print('OP005_BLOCKED:',result['error'],flush=True)
        if d is not None and wheels:
            d.ctrl[wheels]=0.
            if last_arm is not None: d.ctrl[aids]=last_arm
        # Stop stepping immediately; no recovery motion and no claim of physical braking.
        try:
            protected(); result['source_integrity']='PASS'; print('PROTECTED_INPUTS_RECHECK: PASS',flush=True)
        except Exception as integrity_error:
            result['source_integrity']='FAIL'; result['integrity_error']=str(integrity_error)
    finally:
        if d is not None and wheels: d.ctrl[wheels]=0.
        result['motion_executed']=result['steps']>0
        result['post_failure_steps']=0
        with (out/'OP005_Report.json').open('x',encoding='utf-8') as f: json.dump(result,f,indent=2,allow_nan=False)
        print('REPORT_SAVED:',out/'OP005_Report.json',flush=True)
        print('PHYSICS_STEPS:',result['steps'],flush=True)
        print('HARDWARE_INTERFACE_USED: NO\nPHYSICAL_ISOLATION: USER_CONFIRMED_NOT_INDEPENDENTLY_VERIFIED',flush=True)
        print('OP005_RESULT:',result['status'],flush=True)
    return 0 if result['status']=='PASS_SIMULATION_MOTION' else 1


if __name__=='__main__':
    try:
        require(len(sys.argv)==3 and sys.argv[2]=='SIMULATION_ONLY_CONFIRMED','Explicit simulation-only confirmation required')
        sys.exit(main(Path(sys.argv[1])))
    except Exception as exc:
        print(f'OP005_BLOCKED: {type(exc).__name__}: {exc}',flush=True)
        sys.exit(1)
