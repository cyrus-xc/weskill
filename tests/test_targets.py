"""Architecture boundaries and SysV trampoline contracts; no client calls."""
import platform
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch
from weskill.targets import ARM64, X86_64, target_for_digest
from weskill.compatibility import assess_compatibility
from weskill.capabilities import capability_report
from weskill.backend import ExperimentalBackend

ROOT = Path(__file__).resolve().parents[1]

class TargetTests(unittest.TestCase):
    def test_matching_architectures_and_mismatched_host(self):
        for target, aliases in ((ARM64, ('arm64','aarch64')), (X86_64, ('amd64','x86_64'))):
            identity = dict(path='/opt/wechat/wechat',machine=target['machine'],elf_class=64,sha256=target['sha256'])
            for alias in aliases:
                report = assess_compatibility(identity,host_os='Linux',host_architecture=alias)
                self.assertEqual(report['native']['status'],'supported')
                self.assertFalse(report['native']['execution_available'])
            other = 'x86_64' if target is ARM64 else 'aarch64'
            self.assertIn('host_architecture',assess_compatibility(identity,host_os='Linux',host_architecture=other)['native']['unsupported_reasons'])
        self.assertIsNone(target_for_digest('0'*64))

    def test_x86_does_not_inherit_arm_business_evidence(self):
        report=capability_report(X86_64)
        operations={x['id']:x for x in report['capabilities']}
        self.assertEqual(operations['send_private_text']['status'],'prototype_verified')
        self.assertEqual(operations['send_group_text']['status'],'prototype_verified')
        self.assertEqual(operations['publish_moments']['evidence'],[])
        self.assertTrue(all(not x['execution_available'] for x in report['capabilities']))
        self.assertTrue(all(not x['evidence'] for x in capability_report(None)['capabilities']))

    def test_unported_mode_cannot_create_or_submit_business_agent(self):
        with tempfile.TemporaryDirectory() as tmp:
            backend=ExperimentalBackend(123,'/nonexistent/shim',tmp)
            backend.target=X86_64
            backend._ensure_session=Mock(return_value=Mock())
            backend._resources.ensure_bridge=Mock()
            result=backend._run_native('moments_publish',{})
            self.assertEqual(result['status'],'not_submitted')
            self.assertIn('not yet ported',' '.join(result['errors']))
            backend._resources.ensure_bridge.assert_not_called()

    def test_pinned_installed_x86_prologues_and_rtti_layout(self):
        from elftools.elf.elffile import ELFFile
        import hashlib
        path = Path('/opt/wechat/wechat')
        if not path.is_file(): self.skipTest('No installed client')
        with path.open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != X86_64['sha256']:
                self.skipTest('Different installed build')
            stream.seek(0); elf = ELFFile(stream)
            def read(va, count):
                for segment in elf.iter_segments():
                    if segment['p_type'] == 'PT_LOAD' and segment['p_vaddr'] <= va and va+count <= segment['p_vaddr']+segment['p_filesz']:
                        stream.seek(segment['p_offset']+va-segment['p_vaddr']); return stream.read(count)
                self.fail('Unmapped target address')
            for address, expected in [(X86_64['post'],X86_64['post_prologue']),
                    (X86_64['search_business'],X86_64['search_prologue']),
                    *((address,X86_64['adapter_prologue']) for address in X86_64['adapters'].values()),
                    *((entry['offset'],entry['prologue']) for entry in X86_64['native_offsets'].values())]:
                expected=bytes.fromhex(expected);self.assertEqual(read(address,len(expected)),expected)
            relocations={r['r_offset']:r['r_addend'] for r in elf.get_section_by_name('.rela.dyn').iter_relocations()}
            vtable=relocations[X86_64['type_info']]
            rtti=relocations[vtable-8];name=relocations[rtti+8]
            self.assertEqual(read(name,80).split(b'\0')[0],b'N10__cxxabiv117__class_type_infoE')

    @unittest.skipUnless(platform.system() == 'Linux' and platform.machine().lower() in {'aarch64','arm64','x86_64','amd64'}, 'Supported Linux syscall ABI')
    def test_pidfd_fallback_opens_owned_process(self):
        from weskill.message_detector import process_fd
        with patch.dict(os.__dict__):
            os.__dict__.pop('pidfd_open', None)
            descriptor = process_fd(os.getpid())
            os.close(descriptor)

    @unittest.skipUnless(platform.machine().lower() in {'x86_64','amd64'} and shutil.which('cc'), 'Requires x86-64 C compiler')
    def test_actual_sysv_assembly_forwards_hidden_return_and_all_arguments(self):
        source=r'''
#include <assert.h>
#include <stdint.h>
extern void rh_post_x8(void*,void*,void*,uint64_t,void*,void*);
extern void rh_location_x8(void*,void*,uint32_t,void*,void*);
static void post(uint64_t *out,void *executor,void *location,void *wrapper,uint64_t flag) {
 assert(executor==(void*)11 && location==(void*)22 && wrapper==(void*)33 && flag==44);out[0]=55;out[1]=66;
}
static void location(uint64_t *out,void *file,void *function,uint32_t line) {
 assert(file==(void*)77 && function==(void*)88 && line==99);out[0]=111;out[3]=222;
}
int main(void) {
 uint64_t out[4]={0};rh_post_x8((void*)11,(void*)22,(void*)33,44,out,post);
 assert(out[0]==55 && out[1]==66);rh_location_x8((void*)77,(void*)88,99,out,location);
 assert(out[0]==111 && out[3]==222);return 0;
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            c=Path(tmp)/'fixture.c';c.write_text(source);exe=Path(tmp)/'fixture'
            subprocess.run(['cc','-O2',str(c),str(ROOT/'native/readonly_executor_shim.S'),'-o',str(exe)],check=True,capture_output=True)
            subprocess.run([str(exe)],check=True,capture_output=True)

    def test_unported_variants_cannot_create_native_agents(self):
        cases = [('group', {'operation': 'get_group_members', 'refresh': True}),
                 ('group', {'operation': 'remove_group_members'}),
                 ('emoji_query', {'operation': 'search_stickers'}),
                 ('emoji_send', {'source': 'search'})]
        for mode, parameters in cases:
            with self.subTest(mode=mode, parameters=parameters), tempfile.TemporaryDirectory() as tmp:
                backend = ExperimentalBackend(123, '/nonexistent/shim', tmp)
                backend.target = X86_64
                backend._ensure_session = Mock(return_value=Mock())
                backend._resources.create_agent = Mock()
                backend._resources.ensure_bridge = Mock()
                result = backend._run_native(mode, parameters)
                self.assertEqual(result['status'], 'not_submitted')
                self.assertIn('not yet ported', ' '.join(result['errors']))
                backend._resources.create_agent.assert_not_called()
                backend._resources.ensure_bridge.assert_not_called()
