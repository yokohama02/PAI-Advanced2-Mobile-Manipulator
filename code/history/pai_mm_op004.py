"""OP004: build and compile an isolated mobile Panda MJCF. No physics stepping or hardware I/O."""
import datetime as dt
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import stat
import sys
import uuid
import xml.etree.ElementTree as ET

ROOT_NAME = 'PAI_MobileManipulation_2026_20261129_160746_b0974b'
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

def build_xml(folder):
    p = folder / 'panda.xml'; s = folder / 'scene.xml'
    pt = ET.parse(p); pr = pt.getroot(); st = ET.parse(s); sr = st.getroot()
    require(pr.tag == sr.tag == 'mujoco', 'Invalid MJCF roots')
    require(any(i.get('file') == 'panda.xml' for i in sr.findall('include')), 'Unexpected scene include')
    world = pr.find('worldbody'); require(world is not None, 'Missing Panda worldbody')
    bodies = world.findall('body')
    require(len(bodies) == 1 and bodies[0].get('name') == 'link0', 'Unexpected Panda root body')
    arm = bodies[0]
    require(all(abs(float(x)) < 1e-9 for x in arm.get('pos','0 0 0').split()), 'Unexpected Panda mount offset')
    for r in (pr, sr):
        for k in r.findall('keyframe'): r.remove(k)
    world.remove(arm)
    base = ET.SubElement(world, 'body', name='mm_base', pos='0 0 .1205')
    ET.SubElement(base, 'freejoint', name='mm_base_free')
    ET.SubElement(base, 'geom', name='mm_chassis', type='box', pos='0 0 .10', size='.32 .25 .085',
                  mass='35', rgba='.20 .25 .32 1', contype='1', conaffinity='1', friction='1 .005 .0001')
    for name, x, y in (('fl',.24,.30),('fr',.24,-.30),('rl',-.24,.30),('rr',-.24,-.30)):
        wheel = ET.SubElement(base, 'body', name='mm_wheel_'+name, pos=f'{x} {y} 0')
        ET.SubElement(wheel,'joint',name='mm_wheel_joint_'+name,type='hinge',axis='0 1 0',limited='false',damping='.2',armature='.02')
        ET.SubElement(wheel,'geom',name='mm_tire_'+name,type='cylinder',size='.12 .04',quat='.7071067811865476 .7071067811865476 0 0',mass='1.5',rgba='.10 .10 .12 1',contype='1',conaffinity='1',friction='1.1 .005 .0001',condim='3')
    arm.set('pos','0 0 .185'); base.append(arm)
    ET.SubElement(base,'camera',name='mm_front_camera',pos='.30 0 .42',xyaxes='0 -1 0 .35 0 .93675',fovy='50')
    actuators = pr.find('actuator'); require(actuators is not None,'Panda actuators missing')
    require(tuple(a.get('name') for a in actuators) == ARM_ACTUATORS, 'Unexpected Panda actuator order')
    for name in WHEELS:
        ET.SubElement(actuators,'velocity',name='mm_drive_'+name,joint='mm_wheel_joint_'+name,kv='20',ctrllimited='true',ctrlrange='-1 1',forcelimited='true',forcerange='-12 12')
    pt.write(p,encoding='utf-8',xml_declaration=True)
    st.write(s,encoding='utf-8',xml_declaration=True)

def main(root):
    require(os.name=='nt' and sys.version_info[:3]==(3,13,2),'Expected Windows Python 3.13.2')
    root=local(root); require(root.name==ROOT_NAME,'Unexpected project root')
    report_path=root/'logs'/'OP002_Report.json'
    require(digest(report_path)==REPORT_HASH,'OP002 report hash mismatch')
    prev=json.loads(report_path.read_text(encoding='utf-8'))
    require(prev['status']=='PASS_STATIC_PREPARATION' and Path(prev['project_root'])==root,'Invalid OP002 gate')
    require(Path(sys.executable)==Path(prev['python_executable']),'Unexpected shared Python')
    old=local(root/'assets'/'mujoco_menagerie'/'franka_emika_panda')
    inv=prev['panda_asset_inventory']
    archives={'PAI_ThreeRuns_GitHub_READY_83188_20261031.zip':'mobile_robot','PAI_OP015_Public_GitHub_Code_And_Models.zip':'ai_hand','PAI_OP015_Private_Run_Evidence.zip':'private_evidence'}
    def protected():
        verify_inventory(old,inv)
        for name,k in archives.items():
            sha=prev['archive_checks'][k]['sha256']
            require(digest(root/'baseline'/'archives'/name)==sha,'Baseline ZIP changed: '+name)
            require(digest(root.parent/name)==sha,'Downloads ZIP changed: '+name)
        for k in ('mobile_robot','ai_hand'):
            verify_inventory(root/'baseline'/k,prev['archive_checks'][k]['extracted_inventory'])
        require(digest(Path(sys.executable).parent.parent/'pyvenv.cfg')==prev['venv_config_sha256'],'Shared venv configuration changed')
    protected(); print('PROTECTED_INPUTS: PASS',flush=True)
    import numpy as np
    import mujoco as mj
    require(mj.__version__=='3.14.0','Unexpected MuJoCo version')
    print('MUJOCO_IMPORT: PASS',flush=True)
    stamp=dt.datetime.now().strftime('%Y%m%d_%H%M%S')+'_'+uuid.uuid4().hex[:6]
    out=local(root/'outputs')/('OP004_'+stamp); out.mkdir(exist_ok=False)
    result={'operation':'OP004','status':'BLOCKED','output_directory':str(out),'motion_executed':False,'physics_steps':0,'hardware_interface_used':False,'physical_isolation':'NOT_TESTED','renderer_test':'NOT_TESTED'}
    try:
        orig=mj.MjModel.from_xml_path(str(old/'scene.xml')); od=mj.MjData(orig)
        require((orig.nq,orig.nv,orig.nu)==(9,9,8),'Unexpected original Panda dimensions')
        mj.mj_resetDataKeyframe(orig,od,orig.key('home').id); mj.mj_forward(orig,od)
        local_model=out/'scene_copy'; local_model.mkdir()
        for name,sha in inv.items():
            target=local_model/name; target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(local(old/name),target)
            require(digest(target)==sha,'Model copy mismatch: '+name)
        build_xml(local_model)
        scene=local_model/'scene.xml'; m=mj.MjModel.from_xml_path(str(scene)); d=mj.MjData(m)
        require((m.nq,m.nv,m.nu)==(20,19,12),'Unexpected mobile model dimensions')
        require(m.neq==orig.neq,'Equality constraints changed')
        base=m.body('mm_base').id; arm=m.body('link0').id
        require(int(m.body_parentid[arm])==base,'Panda not mounted on chassis')
        require(m.joint('mm_base_free').id>=0 and int(m.jnt_type[m.joint('mm_base_free').id])==int(mj.mjtJoint.mjJNT_FREE),'Base not free')
        for name in ARM_JOINTS:
            a=orig.joint(name).id; b=m.joint(name).id
            require(np.allclose(m.jnt_range[b],orig.jnt_range[a]),'Arm joint range changed: '+name)
            d.qpos[int(m.jnt_qposadr[b])]=od.qpos[int(orig.jnt_qposadr[a])]
        for name in ARM_ACTUATORS:
            a=orig.actuator(name).id; b=m.actuator(name).id
            require(np.allclose(m.actuator_ctrlrange[b],orig.actuator_ctrlrange[a]),'Arm actuator range changed: '+name)
            require(np.allclose(m.actuator_gainprm[b],orig.actuator_gainprm[a]) and np.allclose(m.actuator_biasprm[b],orig.actuator_biasprm[a]),'Arm actuator parameters changed: '+name)
            d.ctrl[b]=od.ctrl[a]
        for name in WHEELS:
            j=m.joint('mm_wheel_joint_'+name).id; a=m.actuator('mm_drive_'+name).id
            require(int(m.jnt_type[j])==int(mj.mjtJoint.mjJNT_HINGE) and int(m.actuator_trnid[a,0])==j,'Wheel actuator mapping failed')
            require(bool(m.actuator_ctrllimited[a]) and np.allclose(m.actuator_ctrlrange[a],[-1,1]),'Wheel speed command limit missing')
            require(bool(m.actuator_forcelimited[a]) and np.allclose(m.actuator_forcerange[a],[-12,12]),'Wheel force limit missing')
            d.ctrl[a]=0
        require(m.camera('mm_front_camera').id>=0,'Camera missing')
        # Persist the original arm home position plus zero wheel commands in the new model only.
        vec=lambda a:' '.join(format(float(v),'.17g') for v in a)
        tree=ET.parse(scene); keys=ET.SubElement(tree.getroot(),'keyframe')
        ET.SubElement(keys,'key',name='mm_home',qpos=vec(d.qpos),ctrl=vec(d.ctrl))
        tree.write(scene,encoding='utf-8',xml_declaration=True)
        m=mj.MjModel.from_xml_path(str(scene)); d=mj.MjData(m)
        mj.mj_resetDataKeyframe(m,d,m.key('mm_home').id); mj.mj_forward(m,d)
        require(d.time==0 and np.all(np.isfinite(d.qpos)) and np.all(np.isfinite(d.qvel)) and np.all(np.isfinite(d.qacc)),'Invalid static state')
        require(np.allclose(d.qvel,0),'Nonzero initial velocity')
        require(all(d.ctrl[m.actuator('mm_drive_'+n).id]==0 for n in WHEELS),'Wheel command not zero')
        def pair_names(model,c):
            return tuple(sorted(model.body(int(model.geom_bodyid[int(g)])).name or 'world' for g in (c.geom1,c.geom2)))
        original_contacts={pair_names(orig,c) for c in od.contact if c.dist<-.002}
        unexpected=[{'bodies':pair_names(m,c),'penetration_m':float(-c.dist)} for c in d.contact if c.dist<-.002 and pair_names(m,c) not in original_contacts]
        result['unexpected_initial_penetration']=unexpected
        require(not unexpected,'Unexpected initial penetration > 2 mm: '+str(unexpected))
        protected(); print('PROTECTED_INPUTS_RECHECK: PASS',flush=True)
        result.update(status='PASS_STATIC_MODEL',scene=str(scene),scene_sha256=digest(scene),panda_xml_sha256=digest(local_model/'panda.xml'),nq=int(m.nq),nv=int(m.nv),nu=int(m.nu),wheel_count=4,arm_joint_count=9,arm_actuator_count=8,equality_constraints=int(m.neq),base_mass_kg=float(m.body_subtreemass[m.body('mm_base').id]),home_qpos=d.qpos.tolist(),home_ctrl=d.ctrl.tolist(),time=float(d.time),initial_contact_count=int(d.ncon),model_inventory={name:digest(local_model/name) for name in inv})
        print('STATIC_MODEL_COMPILE: PASS | NQ: 20 | NV: 19 | NU: 12',flush=True)
        print('PANDA_MAPPING_AND_LIMITS: PASS\nWHEEL_MAPPING_AND_LIMITS: PASS\nHOME_KEYFRAME_AND_ZERO_WHEEL_COMMANDS: PASS\nINITIAL_PENETRATION_CHECK: PASS',flush=True)
        print('MODEL_SCENE:',scene,flush=True)
    except BaseException as exc:
        result['error']=f'{type(exc).__name__}: {exc}'
        raise
    finally:
        rp=out/'OP004_Report.json'
        with rp.open('x',encoding='utf-8') as f: json.dump(result,f,indent=2,allow_nan=False)
        print('REPORT_SAVED:',rp,flush=True)
        print('PHYSICS_STEPS: 0\nROBOT_MOTION_EXECUTED: NO\nPHYSICAL_ISOLATION: NOT_TESTED',flush=True)
        print('OP004_RESULT:',result['status'],flush=True)

if __name__=='__main__':
    try:
        require(len(sys.argv)==2,'Project root required')
        main(Path(sys.argv[1]))
    except BaseException as exc:
        print(f'OP004_BLOCKED: {type(exc).__name__}: {exc}',flush=True)
        sys.exit(1)
