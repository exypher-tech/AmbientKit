"""AmbientKit | Windows desktop colour lighting."""
import argparse
import asyncio
import ctypes
import errno
from functools import lru_cache
import ipaddress
import json
import queue
import re
import socket
import threading
import time
import tkinter as tk
from tkinter import ttk

import cv2
import numpy as np
from zeroconf import ServiceInfo, IPVersion
from zeroconf.asyncio import AsyncZeroconf

SERVICE = '_ambientkit._tcp.local.'

SIZES = ('8x4', '16x9', '32x18', '64x36')
NETWORKS = tuple(map(ipaddress.ip_network, ('10.0.0.0/8', '172.16.0.0/12',
    '192.168.0.0/16', '169.254.0.0/16', '127.0.0.0/8')))


def local(address):
    try:
        ip = ipaddress.IPv4Address(address)
        return any(ip in network for network in NETWORKS)
    except ValueError:
        return False


def lan_address():
    # UDP connect chooses a route without transmitting any packets.
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(('192.0.2.1', 9))
            address = sock.getsockname()[0]
            if local(address):
                return address
    except OSError:
        pass
    try:
        return next(a for a in socket.gethostbyname_ex(socket.gethostname())[2]
                    if local(a) and not a.startswith('127.'))
    except (OSError, StopIteration):
        return '127.0.0.1'


class Stream:
    """Asyncio owns clients. One pending notification per viewer."""
    def __init__(self, address, port, events):
        self.address, self.port, self.events = address, port, events
        self.name = socket.gethostname().split('.')[0][:40] or 'AmbientKit'
        self.clients = {}
        self.frame = None
        self.effects = ''
        self.loop = asyncio.new_event_loop()
        self.done = asyncio.Event()

    def post(self, **changes):
        if not self.loop.is_closed():
            self.loop.call_soon_threadsafe(self.update, changes)

    def update(self, changes):
        if 'effects' in changes:
            self.effects = json.dumps(changes['effects']).encode()
        if 'frame' in changes:
            self.frame = changes['frame']
        for event in self.clients.values():
            event.set()

    async def send(self, writer, event):
        # Type byte, big-endian payload length, then optional data.
        def packet(kind, payload=b''):
            writer.write(kind + len(payload).to_bytes(2, 'big') + payload)

        last, effects = object(), None
        while True:
            try:
                await asyncio.wait_for(event.wait(), 2)
            except asyncio.TimeoutError:
                packet(b'H')
            event.clear()
            if effects != self.effects and self.effects:
                effects = self.effects
                packet(b'E', effects)
            if last is not self.frame:
                last = self.frame
                if last is None:
                    packet(b'S')
                else:
                    packet(b'F', last)
            await asyncio.wait_for(writer.drain(), 2)

    async def handle(self, reader, writer):
        try:
            if not local(writer.get_extra_info('peername')[0]):
                return
            if await asyncio.wait_for(reader.readexactly(4), 4) != b'AK01':
                return
            event = self.clients[writer] = asyncio.Event()
            event.set()
            self.events.put(('count', len(self.clients)))
            sender = asyncio.create_task(self.send(writer, event))
            receiver = asyncio.create_task(reader.read(1))
            try:
                await asyncio.wait((sender, receiver), return_when=asyncio.FIRST_COMPLETED)
            finally:
                for task in (sender, receiver):
                    task.cancel()
                await asyncio.gather(sender, receiver, return_exceptions=True)
                del self.clients[writer]
                self.events.put(('count', len(self.clients)))
        except (OSError, asyncio.IncompleteReadError):
            pass
        finally:
            writer.close()

    async def serve(self):
        discovery = server = listener = None
        try:
            # Windows can reserve a whole range even when no listener is visible.
            # Keep the successful socket open so another app can't claim it.
            ports = (8080, 8090, 8888, 0) if self.port == 8080 else (self.port,)
            for port in ports:
                listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                try:
                    listener.bind((self.address, port))
                except OSError as exc:
                    listener.close()
                    if port == ports[-1] or exc.errno not in (errno.EACCES, errno.EADDRINUSE):
                        raise
                    continue
                self.port = listener.getsockname()[1]
                server = await asyncio.start_server(self.handle, sock=listener, limit=1024)
                break
            if self.address.startswith('127.'):
                raise RuntimeError('Connect to a local network and restart AmbientKit.')
            discovery = AsyncZeroconf(interfaces=[self.address], ip_version=IPVersion.V4Only)
            info = ServiceInfo(SERVICE, self.name + '.' + SERVICE, port=self.port,
                               server=self.name+'.local.', parsed_addresses=[self.address], properties={'version': '1'})
            await discovery.async_register_service(info, allow_name_change=True)
            name = info.name[:-len(SERVICE)-1]
            print('Discoverable as', name, flush=True)
            self.events.put(('device', name))
            await self.done.wait()
        except Exception as error:
            self.events.put(('error', f'Discovery unavailable — {error}'))
        finally:
            if server:
                server.close()
                await server.wait_closed()
            elif listener:
                listener.close()
            for writer in list(self.clients):
                writer.close()
            if discovery:
                await discovery.async_unregister_all_services()
                await discovery.async_close()

    def run(self):
        asyncio.set_event_loop(self.loop)
        try:
            self.loop.run_until_complete(self.serve())
        finally:
            tasks = asyncio.all_tasks(self.loop)
            for task in tasks:
                task.cancel()
            self.loop.run_until_complete(asyncio.gather(*tasks, return_exceptions=True))
            self.loop.close()


def downsample(frame, size):
    small = cv2.resize(frame, size, interpolation=cv2.INTER_AREA)
    return bytes(size) + cv2.cvtColor(small, cv2.COLOR_BGRA2RGB).tobytes()


class Capture:
    def __init__(self, stream):
        self.stream = stream
        self.events = stream.events
        self.commands = queue.Queue()
        self.preview = None

    def publish(self, frame):
        self.preview = frame
        self.stream.post(frame=frame)

    def run(self):
        try:
            import dxcam
            monitors = {}
            for line in dxcam.output_info().splitlines():
                match = re.match(r'Device\[(\d+)\] Output\[(\d+)\]', line)
                if match:
                    monitors[line] = tuple(map(int, match.groups()))
            if not monitors:
                raise RuntimeError('No DXGI displays found')
            self.events.put(('monitors', list(monitors)))
        except Exception as exc:
            self.events.put(('status', f'Display discovery failed — {exc}'))
            return

        camera = monitor = None
        deadline = 0
        while True:
            try:
                try:
                    command = self.commands.get(timeout=max(0, deadline-time.monotonic())
                                                if camera else None)
                except queue.Empty:
                    command = 'grab'
                if command != 'grab':
                    target, size, fps = command
                    if camera and monitor != target:
                        old, camera = camera, None
                        self.publish(None)
                        old.release()
                    if target == 'quit':
                        return
                    if target is None:
                        self.events.put(('status', 'Stopped'))
                        continue
                    if not camera:
                        monitor = target
                        device, output = monitors[monitor]
                        camera = dxcam.create(device_idx=device, output_idx=output,
                                              backend='dxgi', output_color='BGRA')
                        deadline = started = time.monotonic()
                        topology = ctypes.windll.user32.GetSystemMetrics(80)
                        black_since = None
                    # A static desktop may have no new DXGI frame after resizing.
                    resize_pending = self.preview is not None and self.preview[:2] != bytes(size)
                    deadline = min(deadline, time.monotonic() + 1/fps)
                    continue

                now = time.monotonic()
                deadline = now + 1/fps
                if ctypes.windll.user32.GetSystemMetrics(80) != topology:
                    raise RuntimeError('Display layout changed. Restart AmbientKit.')
                if black_since is not None and now-black_since > 5:
                    raise RuntimeError('Black output. Capture may be blocked.')
                frame = camera.grab(copy=False, new_frame_only=not resize_pending)
                if frame is None:
                    if self.preview is None and now-started > 5:
                        raise RuntimeError('No desktop frame. Check display or capture permissions.')
                    continue
                resize_pending = False
                packet = downsample(frame, size)
                if not any(packet[2:]):
                    if black_since is None:
                        black_since = now
                else:
                    black_since = None
                if self.preview is None:
                    self.events.put(('status', 'Live'))
                self.publish(packet)
            except Exception as exc:
                self.publish(None)
                if camera:
                    try:
                        camera.release()
                    except Exception:
                        pass
                    camera = None
                self.events.put(('status', f'Capture stopped — {exc}'))


# Small host preview. The projector does its own scaling and filtering.
MASKS = ('Rectangle', 'Rounded', 'Oval', 'Circle', 'Diamond')


@lru_cache(maxsize=2)
def preview_mask(shape, size, feather):
    # Mirror the projector's inward distance and smoothstep falloff.
    x = np.abs(np.arange(320, dtype=np.float32) - 159.5)
    y = np.abs(np.arange(180, dtype=np.float32)[:, None] - 89.5)
    a, b = 160*size/100, 90*size/100
    if shape == 'Circle':
        distance = b - np.hypot(x, y)
    elif shape == 'Oval':
        distance = b*(1 - np.hypot(x/a, y/b))
    elif shape == 'Diamond':
        distance = b*(1 - x/a - y/b)
    else:
        corner = b*0.42 if shape == 'Rounded' else 0
        dx, dy = x-a+corner, y-b+corner
        distance = (corner - np.minimum(np.maximum(dx, dy), 0)
                    - np.hypot(np.maximum(dx, 0), np.maximum(dy, 0)))
    t = np.clip((distance + (0 if feather else 0.5))/max(1, b*feather/100), 0, 1)
    return (t*t*(3-2*t))[:, :, None]


def preview_image(packet, effects):
    w, h = packet[:2]
    rgb = np.frombuffer(packet, np.uint8, offset=2).reshape(h, w, 3)
    r = effects['blur']/100
    zoom = 1 + 6*r
    image = cv2.resize(rgb, (round(320*zoom), round(180*zoom)))
    if r:
        image = cv2.GaussianBlur(image, (0, 0), 180*r, borderType=cv2.BORDER_REPLICATE)
    y, x = (image.shape[0]-180)//2, (image.shape[1]-320)//2
    image = image[y:y+180, x:x+320]
    grey = cv2.cvtColor(cv2.cvtColor(image, cv2.COLOR_RGB2GRAY), cv2.COLOR_GRAY2RGB)
    s = effects['saturation']/100
    v = effects['brightness']/100
    image = cv2.addWeighted(image, s*v, grey, (1-s)*v, 0)
    mask = effects['mask'], effects['size'], effects['feather']
    if mask != ('Rectangle', 100, 0):
        image = np.rint(image * preview_mask(*mask)).astype(np.uint8)
    return b'P6\n320 180\n255\n' + image.tobytes()


BG, CARD, FG, MUTED, ACCENT = '#10131b', '#1c2130', '#f2f5ff', '#abb6cd', '#78e4cd'


class Panel:
    def __init__(self, root, capture):
        self.root, self.capture, self.stream = root, capture, capture.stream
        self.active = False
        self.effects = dict(blur=5, brightness=100, saturation=100,
                            mask='Rectangle', size=100, feather=0)
        self.previous = None
        root.title('AmbientKit')
        root.configure(bg=BG)
        root.resizable(False, False)
        style = ttk.Style()
        style.theme_use('clam')
        root.option_add('*Font', '{Segoe UI} 10')
        style.configure('.', background=CARD, foreground=FG, font=('Segoe UI', 10))
        style.configure('TButton', background='#323c55', borderwidth=0, padding=(14, 9))
        style.map('TButton', background=[('active', '#435271')])
        style.configure('Start.TButton', background=ACCENT, foreground=BG)
        style.map('Start.TButton', background=[('disabled', '#323c55'), ('active', '#a2f5df')])
        style.map('TCombobox', fieldbackground=[('readonly', '#30394e')],
                  foreground=[('readonly', FG)], selectbackground=[('readonly', '#30394e')])
        style.configure('TCombobox', padding=6, arrowcolor=FG, bordercolor=CARD)
        style.configure('Horizontal.TScale', troughcolor='#374056', background=ACCENT)
        tk.Label(root, text='AmbientKit', bg=BG, fg=FG, font=('Segoe UI', 21, 'bold')).grid(
            row=0, column=0, sticky='w', padx=22, pady=14)
        self.count = tk.Label(root, text='0 projectors', bg=BG, fg=ACCENT)
        self.count.grid(row=0, column=1, sticky='e', padx=24)
        left, right = ttk.Frame(root, padding=20), ttk.Frame(root, padding=20)
        left.grid(row=1, column=0, padx=(22, 8), sticky='nsew')
        right.grid(row=1, column=1, padx=(8, 22), sticky='nsew')

        def choice(title, values, default, width):
            ttk.Label(left, text=title, foreground=MUTED).pack(anchor='w')
            box = ttk.Combobox(left, values=values, state='readonly', width=width)
            box.set(default)
            box.pack(fill='x', pady=(4, 12))
            box.bind('<<ComboboxSelected>>', lambda _: self.configure_capture())
            return box

        self.monitor = choice('Monitor', (), 'Detecting displays…', 48)
        self.size = choice('Colour grid', SIZES, '16x9', 12)
        self.fps = choice('Refresh rate  /  FPS', (5, 10, 15, 20, 24, 30, 45, 60), 30, 12)
        self.mask = choice('Projection mask', MASKS, self.effects['mask'], 16)
        self.mask.bind('<<ComboboxSelected>>', self.choose_mask)
        actions = ttk.Frame(left)
        actions.pack(fill='x', pady=10)
        self.start = ttk.Button(actions, text='Start capture', style='Start.TButton',
                                command=lambda: self.toggle(True), state='disabled')
        self.stop = ttk.Button(actions, text='Stop', command=lambda: self.toggle(False),
                               state='disabled')
        self.start.pack(side='left', expand=True, fill='x', padx=(0, 6))
        self.stop.pack(side='right', expand=True, fill='x')
        self.status = ttk.Label(left, text='Stopped', foreground=ACCENT, wraplength=345)
        self.status.pack(anchor='w', pady=6)
        ttk.Label(right, text='Ambient preview', foreground=MUTED).pack(anchor='w')
        self.canvas = tk.Canvas(right, width=320, height=180, bg='black', highlightthickness=0)
        self.canvas.pack(pady=(6, 10))
        self.item = self.canvas.create_image(0, 0, anchor='nw')
        for parent, key, title, low, limit in [
                (right, 'blur', 'Colour blur', 0, 12),
                (right, 'brightness', 'Brightness', 0, 200),
                (right, 'saturation', 'Saturation', 0, 200),
                (right, 'feather', 'Edge feather', 0, 100),
                (left, 'size', 'Mask size', 20, 100)]:
            row = ttk.Frame(parent)
            if parent is left:
                row.pack(fill='x', before=actions)
            else:
                row.pack(fill='x')
            ttk.Label(row, text=title).pack(side='left')
            label = ttk.Label(row, text=f'{self.effects[key]}%', foreground=ACCENT)
            label.pack(side='right')
            slider = ttk.Scale(parent, from_=low, to=limit, value=self.effects[key],
                               command=lambda val, k=key, l=label: self.adjust(k, l, val))
            slider.pack(fill='x', pady=(0, 5), after=row)
        bottom = ttk.Frame(root, padding=14)
        bottom.grid(row=2, columnspan=2, sticky='ew', padx=22, pady=16)
        ttk.Label(bottom, text='Select this PC in AmbientKit on Android', foreground=MUTED).pack(side='left')
        self.device = ttk.Label(bottom, text='Starting discovery…', wraplength=390, foreground=ACCENT)
        self.device.pack(side='right')
        self.stream.post(effects=self.effects.copy())
        self.poll()

    def choose_mask(self, event):
        self.effects['mask'] = self.mask.get()
        self.stream.post(effects=self.effects.copy())

    def adjust(self, key, label, value):
        self.effects[key] = round(float(value))
        label.configure(text=f'{self.effects[key]}%')
        self.stream.post(effects=self.effects.copy())

    def configure_capture(self):
        if self.active:
            size = tuple(map(int, self.size.get().split('x')))
            self.capture.commands.put((self.monitor.get(), size, int(self.fps.get())))

    def toggle(self, active):
        self.active = active
        self.start.configure(state='disabled')
        self.stop.configure(state='normal' if active else 'disabled')
        if active:
            self.status.configure(text='Starting…')
            self.configure_capture()
        else:
            self.status.configure(text='Stopping…')
            self.capture.commands.put((None, None, None))

    def poll(self):
        while not self.stream.events.empty():
            key, value = self.stream.events.get_nowait()
            if key == 'monitors':
                self.monitor.configure(values=value)
                self.monitor.set(next((m for m in value if 'Primary:True' in m), value[0]))
            elif key == 'count':
                self.count.configure(text=f'{value} projector' + ('' if value == 1 else 's'))
            elif key == 'status':
                self.status.configure(text=value)
                if value != 'Live':
                    self.active = False
                    self.stop.configure(state='disabled')
            else:
                self.device.configure(text=value, foreground=ACCENT if key == 'device' else '#ffab95')
            if self.monitor['values'] and not self.active:
                self.start.configure(state='normal')
        frame = self.capture.preview
        if self.previous != (frame, self.effects):
            self.previous = frame, self.effects.copy()
            if frame:
                self.photo = tk.PhotoImage(data=preview_image(frame, self.effects), format='PPM')
                self.canvas.itemconfigure(self.item, image=self.photo)
            else:
                self.canvas.itemconfigure(self.item, image='')
        self.root.after(100, self.poll)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8080)
    address = lan_address()
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error('Use a port from 1 to 65535.')
    cv2.setNumThreads(1)
    root = tk.Tk()
    stream = Stream(address, args.port, queue.Queue())
    capture = Capture(stream)
    Panel(root, capture)
    network = threading.Thread(target=stream.run, daemon=True)
    worker = threading.Thread(target=capture.run, daemon=True)
    network.start()
    worker.start()
    try:
        root.mainloop()
    finally:
        capture.commands.put(('quit', None, None))
        worker.join(3)
        if network.is_alive() and not stream.loop.is_closed():
            stream.loop.call_soon_threadsafe(stream.done.set)
        network.join(4)


if __name__ == '__main__':
    main()
