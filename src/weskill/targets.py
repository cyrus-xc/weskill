"""Pinned native builds. Unknown binaries never inherit another build's offsets."""
ARM64 = {
    'architecture': 'aarch64', 'machine': 'EM_AARCH64', 'frida_arch': 'arm64',
    'sha256': '71e22a172018bf250b7b70493382bf55024727144eb7f13cf9b312cdf02e5bbc',
    'build_id': '67dcad7dc5ff4c67581b14a89385e3b3bfb4bbfd',
    'version': '4.1.13.26', 'observed_on': '2026-10-18',
    'app_vtable': 0xa1db1c0, 'account_vtable': 0xa1e8d68,
    'mask_chunks': [(0x1589fb0, 16), (0x158c770, 16)],
    'app': 0xa68fbc0, 'post': 0x60d0614, 'location': 0x44cdfec,
    'weak_release': 0x44c6784, 'type_info': 0xa336170,
    'post_prologue': 'ffc306d1',
    'adapters': {'search': 0x6c4c50c, 'send': 0x6c53230, 'media': 0x6c52988},
    'adapter_prologue': 'ff4303d1fd7b09a9f75300f9f6570ba9',
    'search_business': 0x6c924c8,
    'search_prologue': 'fd7bbaa9fc6f01a9fa6702a9f85f03a9',
}
X86_64 = {
    'architecture': 'x86_64', 'machine': 'EM_X86_64', 'frida_arch': 'x64',
    'sha256': '2749535f299ba67feb8ef80cab898bb0531fa8f376b16f8a72db706811c84132',
    'build_id': 'd62bde21b26c5928e7dea826271e21a542b755b5',
    'observed_on': '2026-10-30',
    'app_vtable': 0xa89cba8, 'account_vtable': 0xa8aa750,
    'mask_chunks': [(0x619ffcf, 8), (0x619ffdd, 8), (0x619ffec, 8), (0x619fffb, 8)],
    'app': 0xacf6710, 'post': 0x6247520, 'location': 0x4540bc0,
    'weak_release': 0x45391d0, 'type_info': 0xa91a388,
    'post_prologue': '55415741564154534881ec60010000',
    'adapters': {'search': 0x6f124a0, 'send': 0x6f19410, 'media': 0x6f18b40},
    'adapter_prologue': '415741564154534881ec98000000',
    'search_business': 0x6f5eca0,
    'search_prologue': '554157415641554154534881ec280400',
}
TARGETS = (ARM64, X86_64)


def target_for_digest(digest):
    return next((target for target in TARGETS if target['sha256'] == digest), None)


def public_target(target):
    return {key: target[key] for key in ('architecture', 'sha256', 'build_id', 'version', 'observed_on') if key in target}

# Ported implementation paths; live qualification is narrower (see X86_64.md).
X86_CAPABILITIES = frozenset({'get_messages', 'list_contacts', 'list_groups',
    'send_private_text', 'send_group_text', 'send_image', 'send_file', 'send_emoji',
    'get_group_members', 'list_saved_stickers', 'send_custom_sticker', 'get_friend_info'})
X86_VERIFIED = frozenset({'get_messages', 'list_contacts', 'list_groups', 'send_private_text', 'send_group_text',
    'send_image', 'send_file', 'send_emoji', 'get_group_members', 'list_saved_stickers', 'send_custom_sticker', 'get_friend_info'})

# Qualified x86 translations of native entry coordinates used by shared agents.
X86_64['native_operations'] = {'group': ['get_group_members'], 'emoji_query': ['list_saved_stickers'], 'emoji_send': [None], 'friend_profile': [None]}
X86_64['native_offsets'] = {
    0x5eee0b4: {'offset': 0x60421e0, 'prologue': '4156534883ec184889fb488b351f45cb'},
    0x602cd40: {'offset': 0x619ce90, 'prologue': '4889f8488b4e2848890f488b4e304889'},
    0x5f3c6a8: {'offset': 0x6095540, 'prologue': '4156534883ec584989f64889fb488d05'},
    0x7587a88: {'offset': 0x78b26a0, 'prologue': '554157415641554154534881ecb80100'},
    0x5eed288: {'offset': 0x6041320, 'prologue': '488b05e953cb04c3cccccccccccccccc'},
    0x735c25c: {'offset': 0x45ccfd0, 'prologue': '53488b5f084885db741248c7c0ffffff'},
    0x603c614: {'offset': 0x61adc10, 'prologue': '4156534883ec584989f64889fb488d05'},
    0x6565fdc: {'offset': 0x6783770, 'prologue': '554157415641554154534881eca80100'},
    0x66362d0: {'offset': 0x6867d30, 'prologue': '534889fb488d461031d280be31010000'},
    0x66362e4: {'offset': 0x6867d60, 'prologue': '534889fb488d461031d280be31010000'},
    0x44c6c5c: {'offset': 0x4539690, 'prologue': 'f607017501c3488b7f10e9a12afdffcc'},
    0x48e3ac4: {'offset': 0x496bb00, 'prologue': '415653504989febf08060000e8cf93d0'},
    0x455b6c4: {'offset': 0x6bdd300, 'prologue': '488b02488906488b4208488946084885'},
    0x603c2a4: {'offset': 0x61ad930, 'prologue': '4156534883ec584989f64889fb488d05'},
    0x449cf38: {'offset': 0x450fdb0, 'prologue': '4839f7741b0fb60ef607017517f6c101'},
    0x6305730: {'offset': 0x64ccca0, 'prologue': '4156534883ec184889fb488b02488944'},
    0x63064b0: {'offset': 0x64cdaa0, 'prologue': '41565350488b5f284885db741248c7c0'},
    0x5faa590: {'offset': 0x6111260, 'prologue': '4156534883ec584989f64889fb488d05'},
    0x7547d4c: {'offset': 0x786e260, 'prologue': '554157415641554154534881ec080500'},
    0x5f4a844: {'offset': 0x60a44c0, 'prologue': '8b47048d48fb83f902730a4881c7d002'},
}


def validate_native_operation(target, mode, parameters):
    """Reject unported variants before creating any native business agent."""
    if target['architecture'] != 'x86_64':
        return
    operations = target.get('native_operations', {})
    supported = mode in target['adapters'] or (mode in operations and parameters.get('operation') in operations[mode])
    if mode == 'group' and parameters.get('refresh'):
        supported = False
    if mode == 'emoji_send' and parameters.get('source') != 'saved':
        supported = False
    if not supported:
        raise ValueError(f'Operation {mode} or its requested variant is not yet ported for this x86-64 build')
