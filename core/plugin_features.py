"""One dispatch point for optional, reviewed extensions. Never an MCP or Web plugin host."""
from . import plus_catalog

DEFAULT = 'inherit'


def remember_accent(service):
    # A temporary loss of connectivity must not erase the user's chosen theme.
    value=service.config.get('accent')
    if not isinstance(value,str) or not value.startswith('plugin:plus-'):
        return False
    key=value[7:]
    return key in service.plugins.decorations and service.plugins.states[key]['enabled']


def base_accent(service):
    """Use the user's last ordinary palette whenever a paid skin is not applied."""
    accent = service.config.get('accent')
    if isinstance(accent,str) and accent.startswith('plugin:plus-'):
        accent = service.config.get('base_accent')
    if isinstance(accent,str) and not accent.startswith('plugin:plus-') and service._valid_accent(accent):
        return accent
    return 'violet'


def theme_key(service, target):
    if target!='app':
        selected = service.config.get(target+'_style',DEFAULT)
        if selected!=DEFAULT:
            if isinstance(selected,str) and selected in service.plugins.decorations and service.plugins.enabled(selected):
                return 'plugin:'+selected
            return base_accent(service)
    base = service.config.get('accent','violet')
    if isinstance(base,str) and base.startswith('plugin:plus-') and not service.plugins.enabled(base[7:]):
        return base_accent(service)
    return base


def decor(service, accent):
    if not isinstance(accent,str) or not accent.startswith('plugin:plus-'):
        return None
    key=accent[7:]
    if not service.plugins.enabled(key):
        return None
    # Called by state polling and export jobs. Never reread files on each frame.
    return service.plugins.decorations.get(key)


def art_id(service,accent):
    if decor(service,accent):
        key=accent[7:]
        return key+'/'+service.plugins.active[key]['version']
    return ''


def state(service):
    manager=service.plugins
    access=manager.access.snapshot()
    names = []
    for key in access['freePluginIds']:
        if key == plus_catalog.access.GROUP_REPORT:
            names.append('群聊年报')
        elif key in manager.states:
            names.append(manager.states[key]['name'])
    access['offerNames'] = names
    try:
        voice=manager.require_voice()
    except ValueError:
        voice=''
    annual=theme_key(service,'annual')
    annual_colors=None
    app=theme_key(service,'app')
    if annual!=app:
        from .themes import palette
        annual_colors=palette(service.config['theme'],annual,manager.accents())
    results = manager.check_results.values()
    return dict(access,revision=manager.plus_revision,checking=bool(manager.pending),checkedAt=manager.checked_at,
                refreshOK=bool(results) and all(results),refreshPartial=any(results) and not all(results),voice=voice,
                pluginFailure=manager.failure,annualColors=annual_colors,annualArt=art_id(service,annual),
                styles={target:service.config.get(target+'_style',DEFAULT) for target in ('archive','annual')},
                decoration=art_id(service,app))


def call(service, action, payload):
    manager=service.plugins
    if action in ('plus_activate','plus_verify','plus_release'):
        result=manager.access.call(action[5:],payload)
        if result.get('active') and (manager.plus_revision<0 or manager.check_results.get(plus_catalog.CHANNEL) is False):
            call(service,'plus_refresh',{})
        return result
    if action in ('plus_credentials','plus_clear_credentials'):
        from .assistant import keys
        if action=='plus_clear_credentials' and payload.get('confirm') is not True:
            raise ValueError('请确认清除本机的模型密钥。')
        return keys(service, action=='plus_clear_credentials')
    if action=='plus_swatches':
        # Public stills come from checked publisher receipts, never from private files.
        with service.lock:
            return {key:'data:image/webp;base64,'+spec['thumbnail'] for key,spec in manager.plus_catalog.items()
                    if 'thumbnail' in spec}
    if action=='plus_art':
        from .theme_art import layers
        with service.lock:
            key=str(payload.get('id','')).split('/')[0]
            if key not in manager.decorations:
                raise ValueError('请先安装主题。')
            manager._require(key)
            scene=manager.decorations[key]
        result=layers(scene, 'dark' if payload.get('dark') is True else 'light',key)
        # The desktop can switch modes in one paint without unmounting the skin.
        # A sticker is already identical in both modes, so never duplicate its PNG.
        if payload.get('both') and not getattr(scene,'sticker',None):
            result['darkPicture']=scene['dark']
        return result
    if action=='plus_store':
        import webbrowser
        target=manager.access.store
        if not target:
            raise ValueError('尚未开放购买。')
        if not webbrowser.open(plus_catalog.access.store_url(target)):
            raise ValueError('未能打开浏览器。')
        return {'ok':True}
    if action=='plus_refresh':
        with service.lock:
            if not service._closed:
                manager._queue_check(plus_catalog.CHANNEL)
        return {'ok':True}
    if action=='plus_voice':
        with service.lock:
            voice=payload.get('id')
            if not isinstance(voice,str):
                raise ValueError('请选择可用语音模型。')
            service._save_changes(voice_engine=manager.require_voice(voice))
        return {'ok':True}
    if action=='plus_style':
        with service.lock:
            key=payload.get('id')
            targets=payload.get('targets')
            if (not isinstance(targets,list) or any(t not in ('app','archive','annual') for t in targets)
                    or not isinstance(key,str) or not plus_catalog.paid(key) or key not in manager.decorations):
                raise ValueError('请重新选择主题。')
            manager._require(key)
            config=service.config
            changes={}
            for target,field in [('app','accent'),('archive','archive_style'),('annual','annual_style')]:
                value = 'plugin:'+key if target=='app' else key
                if target in targets:
                    changes[field]=value
                elif config.get(field)==value or (target!='app' and config.get(field,DEFAULT)==DEFAULT and 'app' in targets):
                    changes[field]=base_accent(service) if target=='app' else 'default'
            if changes:
                service._save_changes(**changes)
        return {'ok':True}
    if action=='plus_follow':
        with service.lock:
            service._save_changes(archive_style=DEFAULT,annual_style=DEFAULT)
        return {'ok':True}
    from . import assistant
    return assistant.call(service,action,payload)
