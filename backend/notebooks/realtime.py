import logging

import socketio
from asgiref.sync import async_to_sync, sync_to_async

logger = logging.getLogger(__name__)

sio = socketio.AsyncServer(async_mode='asgi', cors_allowed_origins='*', logger=False)


@sio.event
async def connect(sid, environ, auth):
    token = (auth or {}).get('token') if isinstance(auth, dict) else None
    user = await _user_from_token(token)
    if user is None:
        raise socketio.exceptions.ConnectionRefusedError('sign in first')
    rooms = await _rooms_for(user)
    rooms = [f'user-{user.id}', *rooms]
    for room in rooms:
        await sio.enter_room(sid, room)
    await sio.save_session(sid, {'user_id': user.id, 'name': user.first_name})
    await sio.emit('ready', {'rooms': rooms}, to=sid)


@sio.event
async def disconnect(sid):
    pass


@sio.event
async def typing(sid, data):
    session = await sio.get_session(sid)
    notebook_id = (data or {}).get('group')
    if not session or not notebook_id:
        return
    room = f'group-{notebook_id}'
    if room not in sio.rooms(sid):
        return
    await sio.emit('typing', {'group': notebook_id, 'name': session.get('name')},
                   room=room, skip_sid=sid)


@sio.on('group:join')
async def group_join(sid, data):
    session = await sio.get_session(sid)
    group_id = (data or {}).get('group')
    if not session or not group_id or not await _in_group(session['user_id'], group_id):
        return {'ok': False}
    await sio.enter_room(sid, f'group-{group_id}')
    return {'ok': True, 'you': session['user_id']}


@sync_to_async
def _in_group(user_id, group_id):
    from .models import ChatGroupMember
    try:
        return ChatGroupMember.objects.filter(group_id=int(group_id), user_id=user_id).exists()
    except (TypeError, ValueError):
        return False


@sio.on('live:join')
async def live_join(sid, data):
    session = await sio.get_session(sid)
    room_id = (data or {}).get('room')
    if not session or not room_id or not await _may_watch(session['user_id'], room_id):
        return {'ok': False}
    await sio.enter_room(sid, f'live-{room_id}')
    return {'ok': True}


@sio.on('live:leave')
async def live_leave(sid, data):
    room_id = (data or {}).get('room')
    if room_id:
        await sio.leave_room(sid, f'live-{room_id}')


@sync_to_async
def _may_watch(user_id, room_id):
    from live.services.rounds import may_watch
    return may_watch(user_id, room_id)


@sync_to_async
def _user_from_token(token):
    if not token:
        return None
    from users.authentication import user_for_token
    try:
        return user_for_token(token)
    except Exception as exc:  # noqa: BLE001
        logger.info('Socket auth refused: %s', exc)
        return None


@sync_to_async
def _rooms_for(user):
    from .services.chat import rooms_for_user
    return rooms_for_user(user)


async def _move_users(room: str, user_ids, join: bool) -> None:
    for uid in user_ids:
        for sid, _eio in list(sio.manager.get_participants('/', f'user-{uid}')):
            if join:
                await sio.enter_room(sid, room)
            else:
                await sio.leave_room(sid, room)


def add_to_room(room: str, user_ids) -> None:
    try:
        async_to_sync(_move_users)(room, list(user_ids), True)
    except Exception as exc:  # noqa: BLE001
        logger.warning('Socket room join failed (%s): %s', room, exc)


def remove_from_room(room: str, user_ids) -> None:
    try:
        async_to_sync(_move_users)(room, list(user_ids), False)
    except Exception as exc:  # noqa: BLE001
        logger.warning('Socket room leave failed (%s): %s', room, exc)


def emit_to_room(room: str, event: str, payload: dict) -> None:
    try:
        async_to_sync(sio.emit)(event, payload, room=room)
    except Exception as exc:  # noqa: BLE001
        logger.warning('Socket broadcast failed (%s): %s', event, exc)

