"""Public release checks and resumable staging with isolated synthetic packages."""
import os
os.environ['QT_QPA_PLATFORM']='offscreen'
import unittest,io,json,hashlib,tempfile,zipfile,threading,time
from pathlib import Path
from dataclasses import replace
from unittest.mock import patch
from PySide6.QtWidgets import QApplication
from app_updates import *
from update_controller import UpdateController
from update_widgets import UpdatePanel
APP=QApplication.instance() or QApplication([])

def payload(version='0.7.3',digest='a'*64):
    tag='v'+version;name=f'bailong-desktop-pet-{version}-windows-x64.zip'
    return dict(tag_name=tag,draft=False,prerelease=False,body='# 更新\n- 测试内容',assets=[dict(name=name,size=100,state='uploaded',digest='sha256:'+digest,browser_download_url=f'https://github.com/{REPOSITORY}/releases/download/{tag}/{name}')])

class Response(io.BytesIO):
    def __init__(self,data,status=200,headers=None):super().__init__(data);self.status=status;self.headers=headers or {}

class ReleaseTests(unittest.TestCase):
    def test_versions_include_legacy_and_minor_carry_and_never_downgrade(self):
        self.assertGreater(version_tuple('0.7.2'),version_tuple('v0.6.50'));self.assertGreater(version_tuple('0.8.0'),version_tuple('0.7.9'));self.assertGreater(version_tuple('1.0.0'),version_tuple('0.9.9'));self.assertGreater(version_tuple('1.0.0'),version_tuple('0.10.0'))
        for v in ('0.7.2-beta','../escape','00.7.2','0.7','1;run'):
            with self.assertRaises(UpdateError):version_tuple(v)
    def test_exact_asset_and_repo_required_and_no_drafts_or_prereleases(self):
        p=payload();r=parse_release(p);self.assertEqual(r.version,'0.7.3');self.assertEqual(r.sha256,'a'*64)
        for key in ('draft','prerelease'):
            with self.assertRaises(NoRelease):parse_release(dict(p,**{key:True}))
        p['assets'][0]['browser_download_url']='https://github.com/other/repo/package.zip'
        with self.assertRaises(UpdateError):parse_release(p)
    def test_partial_asset_missing_windows_package_and_bad_size_refused(self):
        for changes in (dict(state='starter'),dict(size=True),dict(size=-2),dict(size=MAX_PACKAGE+1),dict(name='Source code.zip')):
            p=payload();p['assets'][0].update(changes)
            with self.assertRaises(UpdateError):parse_release(p)
    def test_checksum_fallback_is_bound_to_exact_asset_name(self):
        p=payload();p['assets'][0]['digest']=None;name=p['assets'][0]['name'];url=f'https://github.com/{REPOSITORY}/releases/download/v0.7.3/SHA256SUMS.txt'
        p['assets'].append(dict(name='SHA256SUMS.txt',size=100,state='uploaded',browser_download_url=url))
        def fetch(address,headers=None):return Response(json.dumps(p).encode() if address==API else ('b'*64+'  '+name+'\n').encode())
        self.assertEqual(check_release('0.7.2',fetch).sha256,'b'*64)
        def wrong(address,headers=None):return Response(json.dumps(p).encode() if address==API else ('b'*64+'  wrong.zip\n').encode())
        with self.assertRaises(UpdateError):check_release('0.7.2',wrong)
    def test_older_public_version_does_not_require_download_or_checksum_fetch(self):
        p=payload('0.6.50');p['assets'][0]['digest']=None;calls=[]
        def fetch(address,headers=None):calls.append(address);return Response(json.dumps(p).encode())
        self.assertEqual(check_release('0.7.2',fetch).version,'0.6.50');self.assertEqual(calls,[API])
    def test_network_rate_limit_and_no_release_messages(self):
        for code,kind in ((403,UpdateError),(429,UpdateError),(404,NoRelease),(500,UpdateError)):
            with patch('app_updates.read_small',side_effect=urllib.error.HTTPError(API,code,'test',{},None)), patch('app_updates.release_without_api',side_effect=UpdateError('offline fallback')):
                with self.assertRaises(kind):check_release('0.7.2')
    def test_redirects_only_to_https_github_storage(self):
        self.assertTrue(allowed_redirect('https://release-assets.githubusercontent.com/file'))
        for url in ('http://github.com/file','https://github.com.evil.test/file','https://user:pass@github.com/file','https://localhost/file','file:///C:/payload.exe'):
            self.assertFalse(allowed_redirect(url))

class StagingTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.cache=self.root/'updates';self.exe=b'MZ'+os.urandom(700000);self.bytes=self.package(self.exe)
        self.release=replace(parse_release(payload()),size=len(self.bytes),sha256=hashlib.sha256(self.bytes).hexdigest());self.calls=[]
    def tearDown(self):self.tmp.cleanup()
    def package(self,data,entry='release/白龙桌宠-0.7.3-一键部署.exe',extra=False):
        stream=io.BytesIO()
        with zipfile.ZipFile(stream,'w',zipfile.ZIP_STORED) as z:
            z.writestr(entry,data)
            if extra:z.writestr('other/白龙桌宠-0.7.3-一键部署.exe',data)
        return stream.getvalue()
    def opener(self,url,headers=None):
        headers=headers or {};self.calls.append(dict(headers));offset=int(headers['Range'][6:-1]) if headers.get('Range') else 0
        return Response(self.bytes[offset:],206 if offset else 200,{'Content-Range':f'bytes {offset}-{len(self.bytes)-1}/{len(self.bytes)}'})
    def test_stages_only_the_correct_exe_and_records_verified_hashes(self):
        phases=[];path=stage_installer(self.release,self.cache,lambda n,total,phase:phases.append(phase),opener=self.opener)
        self.assertEqual(path.read_bytes(),self.exe);self.assertEqual(path.parent.parent,self.cache)
        receipt=json.loads((path.parent/'receipt.json').read_text());self.assertEqual(receipt['installerSha256'],hashlib.sha256(self.exe).hexdigest());self.assertEqual(receipt['archiveSha256'],self.release.sha256)
        self.assertIn('verifying',phases);self.assertEqual(phases[-1],'ready')
    def test_cancel_and_range_resume_keep_progress_and_exact_final_data(self):
        cancelled=threading.Event();data=self.bytes
        class CancelResponse(Response):
            def read(self,n=-1):value=super().read(n);cancelled.set();return value
        with self.assertRaises(UpdateCancelled):stage_installer(self.release,self.cache,cancel=cancelled.is_set,opener=lambda *args:CancelResponse(data))
        paths=cache_paths(self.cache,'0.7.3');offset=paths['part'].stat().st_size;self.assertGreater(offset,0);self.assertLess(offset,len(data));self.assertFalse(paths['installer'].exists())
        path=stage_installer(self.release,self.cache,opener=self.opener);self.assertEqual(self.calls[0]['Range'],f'bytes={offset}-');self.assertEqual(path.read_bytes(),self.exe)
    def test_server_ignoring_range_restarts_cleanly(self):
        cache_paths(self.cache,'0.7.3')['part'].write_bytes(self.bytes[:20])
        path=stage_installer(self.release,self.cache,opener=lambda *args:Response(self.bytes));self.assertEqual(path.read_bytes(),self.exe)
    def test_invalid_content_range_does_not_append_wrong_bytes(self):
        paths=cache_paths(self.cache,'0.7.3');paths['part'].write_bytes(self.bytes[:20])
        with self.assertRaises(UpdateError):stage_installer(self.release,self.cache,opener=lambda *args:Response(self.bytes,206,{'Content-Range':'bytes 0-4/5'}))
        self.assertEqual(paths['part'].read_bytes(),self.bytes[:20])
    def test_truncated_download_can_continue(self):
        with self.assertRaises(UpdateError):stage_installer(self.release,self.cache,opener=lambda *args:Response(self.bytes[:100]))
        self.assertEqual(stage_installer(self.release,self.cache,opener=self.opener).read_bytes(),self.exe)
    def test_bad_hash_never_stages_installer_and_can_retry(self):
        wrong=replace(self.release,sha256='0'*64)
        with self.assertRaises(UpdateError):stage_installer(wrong,self.cache,opener=self.opener)
        paths=cache_paths(self.cache,'0.7.3');self.assertFalse(paths['part'].exists());self.assertFalse(paths['installer'].exists())
        self.assertEqual(stage_installer(self.release,self.cache,opener=self.opener).read_bytes(),self.exe)
    def test_zip_paths_duplicate_exes_and_non_executable_refused(self):
        for data in (self.package(self.exe,'../../白龙桌宠-0.7.3-一键部署.exe'),self.package(self.exe,'C:/白龙桌宠-0.7.3-一键部署.exe'),self.package(self.exe,extra=True),self.package(b'not executable')):
            cache=Path(tempfile.mkdtemp(dir=self.root));r=replace(self.release,size=len(data),sha256=hashlib.sha256(data).hexdigest())
            with self.assertRaises(UpdateError):stage_installer(r,cache,opener=lambda *args:Response(data))
            self.assertFalse(cache_paths(cache,'0.7.3')['installer'].exists())
        self.assertFalse((self.root/'白龙桌宠-0.7.3-一键部署.exe').exists())
    def test_cached_verified_archive_is_reused_without_network(self):
        stage_installer(self.release,self.cache,opener=self.opener)
        with patch('app_updates.open_url',side_effect=AssertionError('Network not needed')):
            self.assertEqual(stage_installer(self.release,self.cache,opener=lambda *args:(_ for _ in ()).throw(AssertionError())).read_bytes(),self.exe)
    def test_completed_cache_cleanup_preserves_unrelated_files_and_future_downloads(self):
        stage_installer(self.release,self.cache,opener=self.opener);unrelated=self.cache/'notes.txt';unrelated.write_text('keep');future=self.cache/'0.7.4';future.mkdir();(future/'package.zip.part').write_bytes(b'keep')
        prune_completed(self.cache,'0.7.3');self.assertFalse((self.cache/'0.7.3').exists());self.assertTrue(unrelated.exists());self.assertEqual((future/'package.zip.part').read_bytes(),b'keep')
    def test_locked_installer_keeps_receipt_for_a_later_cleanup(self):
        stage_installer(self.release,self.cache,opener=self.opener);paths=cache_paths(self.cache,'0.7.3');unlink=Path.unlink
        def locked(path,*args,**kwargs):
            if path==paths['installer']:raise PermissionError('running installer')
            return unlink(path,*args,**kwargs)
        with patch.object(Path,'unlink',locked):prune_completed(self.cache,'0.7.3')
        self.assertTrue(paths['receipt'].is_file());self.assertTrue(paths['installer'].is_file())
        prune_completed(self.cache,'0.7.3');self.assertFalse(paths['receipt'].parent.exists())

class ControllerTests(unittest.TestCase):
    def setUp(self):
        # The update flow under test is the Windows one; macOS builds switch it off.
        patcher=patch('update_controller.UNSUPPORTED',False);patcher.start();self.addCleanup(patcher.stop)
    def wait(self,condition):
        deadline=time.monotonic()+3
        while not condition():APP.processEvents();time.sleep(.003);self.assertLess(time.monotonic(),deadline)
    def test_check_only_never_downloads_and_older_public_version_cannot_install(self):
        with tempfile.TemporaryDirectory() as folder:
            c=UpdateController('0.7.2',Path(folder),allow_auto=False);panel=UpdatePanel(c);panel.show()
            try:
                with patch('update_controller.check_release',return_value=parse_release(payload('0.6.50'))),patch('update_controller.stage_installer') as download:
                    c.check();self.wait(lambda:c.job is None);download.assert_not_called();self.assertEqual(c.state['phase'],'current');self.assertFalse(c.download_install());self.assertIn('本机版本较新',panel.status.text());self.assertFalse(panel.install.isVisible())
            finally:c.shutdown();panel.close();panel.deleteLater();c.deleteLater();APP.processEvents()
    def test_new_release_requires_click_and_emits_installer_only_after_verified_job(self):
        with tempfile.TemporaryDirectory() as folder:
            c=UpdateController('0.7.2',Path(folder),allow_auto=False);ready=[];c.installerReady.connect(ready.append)
            try:
                with patch('update_controller.check_release',return_value=parse_release(payload())),patch('update_controller.stage_installer',return_value=Path(folder)/'installer.exe') as download:
                    c.check();self.wait(lambda:c.job is None);self.assertEqual(c.state['phase'],'available');download.assert_not_called();self.assertEqual(ready,[])
                    c.download_install();self.wait(lambda:c.job is None);self.assertEqual(ready,[str(Path(folder)/'installer.exe')])
            finally:c.shutdown();c.deleteLater();APP.processEvents()
    def test_duplicate_checks_are_coalesced_and_shutdown_is_async(self):
        gate=threading.Event()
        def slow(*args,**kw):gate.wait(2);return parse_release(payload())
        with tempfile.TemporaryDirectory() as folder:
            c=UpdateController('0.7.2',Path(folder),allow_auto=False)
            try:
                with patch('update_controller.check_release',side_effect=slow) as query:
                    self.assertTrue(c.check());self.assertFalse(c.check());self.assertFalse(c.shutdown());gate.set();self.wait(lambda:c.job is None);self.assertEqual(query.call_count,1);self.assertFalse(c.download_install())
            finally:gate.set();c.shutdown();c.deleteLater();APP.processEvents()
    def test_automatic_checks_stop_when_disabled_and_never_auto_download(self):
        with tempfile.TemporaryDirectory() as folder:
            c=UpdateController('0.7.2',Path(folder),allow_auto=True)
            try:c.configure(True);self.assertTrue(c.initial.isActive());c.configure(False);self.assertFalse(c.initial.isActive());self.assertFalse(c.timer.isActive());self.assertFalse(c.install_requested)
            finally:c.shutdown();c.deleteLater();APP.processEvents()

    def test_fork_repo_dmg_and_portable_zip_staging(self):
        from material_store import MaterialStore
        self.assertEqual(REPOSITORY,'jyfjyta/codex-bailong-desktop-pet')
        # Classic animation store still stays pointed at upstream Wunsch2048
        self.assertIn('Wunsch2048/codex-bailong-desktop-pet',
            __import__('inspect').getsource(MaterialStore.ensure))

        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            # 1) macOS DMG release + .sha256 single-file checksum fallback
            dmg_bytes=b'UDIF-DMG-PAYLOAD'*64
            dmg_sha=hashlib.sha256(dmg_bytes).hexdigest()
            dmg_name='bailong-desktop-pet-1.0.9-macos-arm64.dmg'
            dmg_rel_json=dict(
                tag_name='v1.0.9',draft=False,prerelease=False,body='mac update',
                assets=[
                    dict(name=dmg_name,size=len(dmg_bytes),state='uploaded',digest=None,
                         browser_download_url=f'https://github.com/{REPOSITORY}/releases/download/v1.0.9/{dmg_name}'),
                    dict(name=dmg_name+'.sha256',size=80,state='uploaded',
                         browser_download_url=f'https://github.com/{REPOSITORY}/releases/download/v1.0.9/{dmg_name}.sha256'),
                ],
            )
            rel_dmg=ensure_checksum(parse_release(dmg_rel_json,platform='darwin'),
                opener=lambda u,h=None:Response(f'{dmg_sha}  {dmg_name}\n'.encode()))
            self.assertEqual(rel_dmg.kind,'dmg')
            staged_dmg=stage_installer(rel_dmg,root/'dmg_cache',opener=lambda u,h=None:Response(dmg_bytes))
            self.assertEqual(staged_dmg.read_bytes(),dmg_bytes)

            # 2) Windows portable ZIP (top-level folder wrapping BailongEnhanced.exe + _internal DLL)
            pbuf=io.BytesIO()
            with zipfile.ZipFile(pbuf,'w',zipfile.ZIP_DEFLATED) as zf:
                zf.writestr('bailong-desktop-pet-1.0.9-windows-x64/BailongEnhanced.exe',b'MZportable-bin')
                zf.writestr('bailong-desktop-pet-1.0.9-windows-x64/_internal/runtime.dll',b'DLL-DATA')
            pbytes=pbuf.getvalue()
            psha=hashlib.sha256(pbytes).hexdigest()
            win_rel_json=payload('1.0.9',digest=psha)
            rel_win=replace(parse_release(win_rel_json,platform='win32'),size=len(pbytes),sha256=psha)
            staged_exe=stage_installer(rel_win,root/'win_cache',opener=lambda u,h=None:Response(pbytes))
            self.assertEqual(staged_exe.name,'BailongEnhanced.exe')
            self.assertEqual(staged_exe.read_bytes(),b'MZportable-bin')
            self.assertEqual((staged_exe.parent/'_internal'/'runtime.dll').read_bytes(),b'DLL-DATA')

    def test_macos_ca_bundle_proxy_merge_and_ssl_error_reporting(self):
        import bundled_tls, ssl, sys
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as folder:
            ca_file=Path(folder)/'system_cacert.pem'
            certifi_file=Path(folder)/'certifi_cacert.pem'
            ca_file.write_text('-----BEGIN CERTIFICATE-----\nMIIB\n-----END CERTIFICATE-----\n',encoding='utf-8')
            certifi_file.write_text('-----BEGIN CERTIFICATE-----\nMIIC\n-----END CERTIFICATE-----\n',encoding='utf-8')
            old_ssl_env=os.environ.pop('SSL_CERT_FILE',None)
            try:
                fake_paths=SimpleNamespace(cafile=str(Path(folder)/'missing.pem'))
                with patch.dict(sys.modules,{'certifi':None}), \
                     patch('bundled_tls.sys.platform','darwin'), \
                     patch('bundled_tls.ssl.get_default_verify_paths',return_value=fake_paths), \
                     patch('bundled_tls.MACOS_CA_CANDIDATES',(str(ca_file),)):
                    found=bundled_tls.ensure_ca_bundle()
                self.assertEqual(found,str(ca_file))
                self.assertEqual(os.environ.get('SSL_CERT_FILE'),str(ca_file))

                os.environ.pop('SSL_CERT_FILE',None)
                with patch.dict(sys.modules,{'certifi':SimpleNamespace(where=lambda:str(certifi_file))}), \
                     patch('bundled_tls.sys.platform','darwin'), \
                     patch('bundled_tls.ssl.get_default_verify_paths',return_value=fake_paths), \
                     patch('bundled_tls.MACOS_CA_CANDIDATES',(str(ca_file),)):
                    found_certifi=bundled_tls.ensure_ca_bundle()
                self.assertEqual(found_certifi,str(certifi_file))
                self.assertEqual(os.environ.get('SSL_CERT_FILE'),str(certifi_file))
            finally:
                os.environ.pop('SSL_CERT_FILE',None)
                if old_ssl_env is not None:os.environ['SSL_CERT_FILE']=old_ssl_env

        with patch('bundled_tls.sys.platform','darwin'), \
             patch('bundled_tls.urllib.request.getproxies_environment',return_value={'no':'localhost'}), \
             patch('bundled_tls.urllib.request.getproxies_macosx_sysconf',return_value={'http':'http://127.0.0.1:7890','https':'http://127.0.0.1:7890','no':'*.local'},create=True):
            merged=bundled_tls.effective_proxies()
        self.assertEqual(merged,{'no':'localhost','http':'http://127.0.0.1:7890','https':'http://127.0.0.1:7890'})

        cert_err=urllib.error.URLError(ssl.SSLCertVerificationError(1,'certificate verify failed'))
        with patch('app_updates.read_small',side_effect=cert_err):
            with self.assertRaises(UpdateError) as ctx:
                check_release('1.0.5')
        self.assertIn('证书校验失败',str(ctx.exception))

        captured=[]
        class DummyOpener:
            def open(self,req,timeout=12):return Response(b'ok')
        def fake_builder(*handlers):
            captured.extend(handlers)
            return DummyOpener()
        with patch('app_updates.build_https_opener',side_effect=fake_builder):
            with open_url(API) as resp:
                self.assertEqual(resp.read(),b'ok')
        self.assertTrue(any(isinstance(h,GitHubRedirect) for h in captured))

    def test_ssl_eof_tolerance_transient_classifier_and_archive_resume(self):
        import bundled_tls, ssl, urllib.error, app_updates
        ctx=bundled_tls.default_ssl_context()
        if hasattr(ssl,'OP_IGNORE_UNEXPECTED_EOF'):
            self.assertTrue(bool(ctx.options & ssl.OP_IGNORE_UNEXPECTED_EOF))

        self.assertTrue(bundled_tls.is_transient_network_error(ssl.SSLEOFError(8,'EOF occurred in violation of protocol')))
        self.assertTrue(bundled_tls.is_transient_network_error(urllib.error.URLError(ssl.SSLEOFError(8,'EOF'))))
        self.assertFalse(bundled_tls.is_transient_network_error(ssl.SSLCertVerificationError(1,'certificate verify failed')))
        self.assertFalse(bundled_tls.is_transient_network_error(urllib.error.URLError(ssl.SSLCertVerificationError(1,'verify failed'))))
        self.assertFalse(bundled_tls.is_transient_network_error(urllib.error.HTTPError(API,404,'not found',{},None)))

        with tempfile.TemporaryDirectory() as folder:
            cache=Path(folder)/'updates'
            exe=b'MZ'+os.urandom(128*1024)
            buf=io.BytesIO()
            with zipfile.ZipFile(buf,'w',zipfile.ZIP_STORED) as zf:
                zf.writestr('release/白龙桌宠-0.7.3-一键部署.exe',exe)
            arc=buf.getvalue()
            rel=replace(parse_release(payload()),size=len(arc),sha256=hashlib.sha256(arc).hexdigest())
            split=len(arc)//2
            calls=[]
            class DropResponse(Response):
                def __init__(self,chunk):
                    super().__init__(chunk,200);self._raised=False
                def read(self,n=-1):
                    out=super().read(n)
                    if out:return out
                    if not self._raised:
                        self._raised=True
                        raise ssl.SSLEOFError(8,'EOF occurred in violation of protocol')
                    return b''
            def flaky_opener(url,headers=None):
                headers=headers or {};calls.append(dict(headers))
                if 'Range' not in headers:return DropResponse(arc[:split])
                offset=int(headers['Range'][6:-1])
                return Response(arc[offset:],206,{'Content-Range':f'bytes {offset}-{len(arc)-1}/{len(arc)}'})
            with patch.object(app_updates,'RETRY_BACKOFF_BASE',0.0):
                staged=stage_installer(rel,cache,opener=flaky_opener)
            self.assertEqual(staged.read_bytes(),exe)
            self.assertEqual(calls[1]['Range'],f'bytes={split}-')


if __name__=='__main__':unittest.main()
