"""OP002-C: isolate project assets and reuse existing Python without package copying."""
import ast
import datetime as dt
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import stat
import subprocess
import sys
import uuid
import zipfile

ARCHIVES = {
    'mobile_robot': ('PAI_ThreeRuns_GitHub_READY_83188_20261031.zip', 'b062a02e5386a68f7ade64507f516ac223d7488605095dd71c6f128c96b06be0'),
    'ai_hand': ('PAI_OP015_Public_GitHub_Code_And_Models.zip', 'bf7aabd472ad89df6250c650ac2597454cde5111bb85e241c60dcd74a4b3c5bb'),
    'private_evidence': ('PAI_OP015_Private_Run_Evidence.zip', 'be37825fd1566d0db2ba1c6bec92f4c683af0b7f0acdbff3e646b28c31bdcf86'),
}
EXPECTED = {'mujoco':'3.14.0','numpy':'2.2.3','scikit-learn':'1.6.1','scipy':'1.15.2','joblib':'1.4.2','pillow':'11.1.0','imageio':'2.38.2','imageio-ffmpeg':'0.8.1'}
SPECIAL = 0x441400  # reparse/offline/recall attributes

def require(condition, message):
    if not condition:
        raise RuntimeError(message)

def direct_windows_attributes(path):
    # GetFileAttributesW is a path query, not a directory enumeration.
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    get_attr = kernel.GetFileAttributesW
    get_attr.argtypes = [wintypes.LPCWSTR]
    get_attr.restype = wintypes.DWORD
    drive_type = kernel.GetDriveTypeW
    drive_type.argtypes = [wintypes.LPCWSTR]
    drive_type.restype = wintypes.UINT
    require(drive_type(path.anchor) == 3, f'Not a fixed local drive: {path}')
    value = get_attr(str(path))
    if value == 0xFFFFFFFF:
        raise ctypes.WinError(ctypes.get_last_error())
    return value


def verify_regular_local(path, info, direct_query=None):
    attrs = getattr(info, 'st_file_attributes', 0)
    tag = getattr(info, 'st_reparse_tag', 0)
    # Unambiguous offline, reparse, and recall-on-data-access remain blocked.
    require(not stat.S_ISLNK(info.st_mode) and tag == 0 and not (attrs & 0x401400), f'Nonlocal or linked path: {path}')
    require(stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode), f'Not a regular file/directory: {path}')
    if attrs & 0x40000:
        require(os.name == 'nt' or direct_query is not None, f'Ambiguous attribute on non-Windows path: {path}')
        direct = (direct_query or direct_windows_attributes)(path)
        # 0x40000 in the direct attribute query is EA, not the directory-enumeration-only RECALL_ON_OPEN.
        # Do not permit inconsistent queries or any other blocked bit.
        require(direct & 0x40000 and not (direct & 0x401400), f'Ambiguous or nonlocal direct attributes: {path}: 0x{direct:08X}')
        require(bool(direct & 0x10) == stat.S_ISDIR(info.st_mode), f'File type mismatch: {path}')
        return 'DIRECT_EA_CONFIRMED'
    return 'REGULAR_LOCAL'


def local(path):
    path = Path(path).absolute()
    for p in (path, *path.parents):
        verify_regular_local(p, p.lstat())
    return path

def digest(path):
    with local(path).open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()

def inventory(root, skip_cache=False):
    root = local(root)
    require(root.is_dir(), f'Not a directory: {root}')
    result = {}
    for folder, dirs, files in os.walk(root, followlinks=False):
        dirs.sort(); files.sort()
        if skip_cache:
            dirs[:] = [d for d in dirs if d != '__pycache__']
        for d in dirs:
            local(Path(folder)/d)
        for f in files:
            if skip_cache and f.endswith(('.pyc','.pyo')):
                continue
            entry = Path(folder)/f
            p = local(entry)
            require(p.is_file(), f'Nonregular file: {p}')
            result[entry.relative_to(root).as_posix()] = digest(p)
    return result

def copy_tree_verified(src, dst, before, skip_cache=False):
    dst.mkdir(parents=True, exist_ok=True)
    for name, expected in before.items():
        source = local(src/name)
        target = dst/name
        target.parent.mkdir(parents=True, exist_ok=True)
        require(not target.exists(), f'Output already exists: {target}')
        shutil.copyfile(source,target)
        require(digest(target)==expected, f'Copy hash mismatch: {name}')
    require(inventory(src,skip_cache)==before, f'Source tree changed: {src}')
    require(inventory(dst,skip_cache)==before, f'Copy inventory mismatch: {dst}')

def archive_check(path, expected):
    require(digest(path)==expected, f'Archive SHA256 mismatch: {path.name}')
    seen = set(); sources = 0; total = 0
    with zipfile.ZipFile(path) as z:
        for info in z.infolist():
            name = info.filename
            pp = PurePosixPath(name)
            parts = pp.parts
            require(parts and not pp.is_absolute() and '\\' not in name and all(p not in ('..','.') and ':' not in p and not p.endswith((' ','.')) and not any(ord(c)<32 or c in '<>"|?*' for c in p) and p.split('.')[0].upper() not in {'CON','PRN','AUX','NUL',*[f'COM{i}' for i in range(1,10)],*[f'LPT{i}' for i in range(1,10)]} for p in parts), f'Unsafe ZIP member: {name}')
            key = '/'.join(parts).casefold()
            require(key not in seen, f'Duplicate ZIP member: {name}')
            seen.add(key)
            require(not stat.S_ISLNK(info.external_attr >> 16), f'ZIP link: {name}')
            require(not info.flag_bits & 1, f'Encrypted member: {name}')
            total += info.file_size
            require(total<=100*1024**2, 'Unexpected expanded archive size')
            if name.endswith('.py'):
                ast.parse(z.read(info),filename=name)
                sources += 1
        require(z.testzip() is None, f'ZIP CRC failure: {path.name}')
        if 'ThreeRuns' in path.name:
            require('03_ai_version2/inference/approach_risk.py' in seen,'Mobile AI2 source missing')
        elif 'Public' in path.name:
            require('models/threeclass_matched_model_r1.joblib' in seen and 'project_code/stage_sphere_ai_r1/code/op013s_infer.py' in seen,'Final hand assets missing')
        return {'sha256':expected,'members':len(z.infolist()),'python_sources_parsed':sources,'expanded_bytes':total}

def extract_verified(path, dst):
    dst.mkdir(parents=True, exist_ok=False)
    with zipfile.ZipFile(path) as z:
        for i in z.infolist():
            target = dst.joinpath(*PurePosixPath(i.filename).parts)
            if i.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with z.open(i) as src, target.open('xb') as out:
                    shutil.copyfileobj(src,out)
                require(digest(target)==hashlib.sha256(z.read(i)).hexdigest(),f'Extract hash mismatch: {i.filename}')
    return inventory(dst)

def package_metadata(root):
    result = {}
    for d in sorted(local(root).glob('*.dist-info')):
        meta = local(d/'METADATA')
        name = version = None
        with meta.open('r',encoding='utf-8',errors='replace') as f:
            for line in f:
                if not line.strip(): break
                if line.startswith('Name: '): name=line[6:].strip().lower().replace('_','-')
                if line.startswith('Version: '): version=line[9:].strip()
                if name and version: break
        if name and version: result[name]=version
    return result

def main(downloads):
    require(os.name=='nt','Windows only')
    downloads=local(downloads)
    require(sys.version_info[:3]==(3,13,2),'Unexpected Python version')
    require(shutil.disk_usage(downloads).free>=20*1024**3,'Free disk below 20 GiB')
    hand=local(downloads/'PAI_HandSort_2026')
    old_venv=local(hand/'.venv')
    cfg=dict((x.strip() for x in l.split('=',1)) for l in local(old_venv/'pyvenv.cfg').read_text(encoding='utf-8').splitlines() if '=' in l)
    require(cfg.get('include-system-site-packages','').lower()=='true','Unexpected original venv setting')
    base=local(Path(cfg['home']))
    base_python=local(base/'python.exe')
    base_site=local(base/'Lib'/'site-packages')
    old_site=local(old_venv/'Lib'/'site-packages')
    require(local(Path(sys.executable))==local(old_venv/'Scripts'/'python.exe'),'Unexpected launcher Python')
    current={**package_metadata(base_site),**package_metadata(old_site)}
    for k,v in EXPECTED.items(): require(current.get(k)==v, f'Package metadata mismatch: {k}: {current.get(k)}')
    print('PACKAGE_METADATA: PASS',flush=True)
    archive_reports={}
    for key,(name,expected) in ARCHIVES.items():
        p=local(downloads/name)
        archive_reports[key]=archive_check(p,expected)
        print(f'ARCHIVE_{key.upper()}_SHA256_CRC: PASS | PYTHON_SOURCES: {archive_reports[key]["python_sources_parsed"]}',flush=True)
    repo=local(hand/'assets'/'mujoco_menagerie')
    panda=local(repo/'franka_emika_panda')
    require((panda/'panda.xml').is_file() and (panda/'scene.xml').is_file(),'Panda XML files missing')
    asset_inventory=inventory(panda)
    require(len(asset_inventory)>2,'Panda mesh assets not found')
    config_before=digest(old_venv/'pyvenv.cfg')
    print('VENV_COPY: NOT_REQUIRED_SHARED_ENVIRONMENT',flush=True)
    stamp=dt.datetime.now().strftime('%Y%m%d_%H%M%S')+'_'+uuid.uuid4().hex[:6]
    root=downloads/('PAI_MobileManipulation_2026_'+stamp)
    root.mkdir(exist_ok=False)
    print(f'NEW_PROJECT_ROOT: {root}',flush=True)
    report={'operation':'OP002-C','project_root':str(root),'status':'IN_PROGRESS','archive_checks':archive_reports,'package_metadata':{k:current[k] for k in EXPECTED},'runtime_compatibility':'NOT_TESTED','physical_isolation':'NOT_TESTED','source_execution':'NO','model_deserialization':'NO','simulation_started':'NO','motion_executed':'NO'}
    report_path=root/'logs'/'OP002_Report.json'
    report_path.parent.mkdir()
    try:
        for d in ('baseline/archives','src','ai','models','safety','tests','outputs','reports','submission','assets/mujoco_menagerie'):
            (root/d).mkdir(parents=True,exist_ok=True)
        for key,(name,expected) in ARCHIVES.items():
            dst=root/'baseline'/'archives'/name
            shutil.copyfile(local(downloads/name),dst)
            archive_check(dst,expected)
            if key!='private_evidence':
                report['archive_checks'][key]['extracted_inventory']=extract_verified(dst,root/'baseline'/key)
            print(f'BASELINE_{key.upper()}: PASS',flush=True)
        copy_tree_verified(panda,root/'assets'/'mujoco_menagerie'/'franka_emika_panda',asset_inventory)
        # Preserve repository license if available; do not clone or access network.
        license_path=repo/'LICENSE'
        if license_path.is_file():
            expected=digest(license_path)
            shutil.copyfile(local(license_path),root/'assets'/'mujoco_menagerie'/'LICENSE')
            require(digest(root/'assets'/'mujoco_menagerie'/'LICENSE')==expected,'License copy mismatch')
        report['panda_asset_inventory']=asset_inventory
        report['panda_revision']='370c439 recorded in previous package; local Git revision not independently verified'
        print(f'PANDA_ASSET_COPY: PASS | FILES: {len(asset_inventory)}',flush=True)
        report['venv_mode']='Existing venv shared by policy; no package copying, installation, import, or modification by this operation.'
        report['python_executable']=str(sys.executable)
        report['venv_config_sha256']=config_before
        print('SHARED_PYTHON_STATIC_METADATA: PASS',flush=True)
        for key,(name,expected) in ARCHIVES.items(): require(digest(downloads/name)==expected,f'Original archive changed: {name}')
        require(inventory(panda)==asset_inventory,'Original Panda assets changed')
        require(digest(old_venv/'pyvenv.cfg')==config_before,'Original venv config changed')
        require({**package_metadata(base_site),**package_metadata(old_site)}==current,'Original package metadata changed')
        print('SHARED_ENV_CONFIG_METADATA_RECHECK: PASS',flush=True)
        print('FULL_VENV_HASH: NOT_TESTED',flush=True)
        print('ORIGINAL_SOURCE_HASH_RECHECK: PASS',flush=True)
        report['status']='PASS_STATIC_PREPARATION'
    except BaseException as exc:
        report['status']='BLOCKED'
        report['error']=f'{type(exc).__name__}: {exc}'
        raise
    finally:
        report_path.write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')
        print(f'REPORT_SAVED: {report_path}',flush=True)
        print('PACKAGE_INSTALLATION: NO\nMODEL_DESERIALIZED: NO\nORIGINAL_CODE_EXECUTED: NO\nSIMULATION_STARTED: NO\nROBOT_MOTION_EXECUTED: NO\nPHYSICAL_ISOLATION: NOT_TESTED\nRUNTIME_COMPATIBILITY: NOT_TESTED',flush=True)
        print(f'OP002_RESULT: {report["status"]}',flush=True)

if __name__=='__main__':
    try:
        require(len(sys.argv)==2,'Downloads path required')
        main(Path(sys.argv[1]))
    except BaseException as exc:
        print(f'OP002C_BLOCKED: {type(exc).__name__}: {exc}',flush=True)
        try:
            failure_path=Path(__file__).parent/'OP002C_Failure.json'
            with failure_path.open('x',encoding='utf-8') as f:
                json.dump({'operation':'OP002-C','status':'BLOCKED','error':f'{type(exc).__name__}: {exc}'},f,indent=2)
            print(f'FAILURE_REPORT_SAVED: {failure_path}',flush=True)
        except Exception as report_exc:
            print(f'FAILURE_REPORT_ERROR: {report_exc}',flush=True)
        sys.exit(1)
