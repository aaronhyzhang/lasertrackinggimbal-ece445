"""Enter-to-arm test for dual-axis Ethernet ARM firmware; owns both endpoints.

Stop vision/other motion clients first. Calibration and mechanical zero must
already be complete. This script holds the supplied absolute targets until
Ctrl-C, S2, a fault, or --duration; it does not hand ownership to vision.
"""
import argparse
import math
import time
from position_client import Client


def preflight(clients, targets):
    if len(clients) != 2 or len(targets) != 2:
        raise ValueError('Both axis clients and targets are required')
    for axis, (client, target) in enumerate(zip(clients, targets)):
        status = client.request('STATUS')
        cfg = client.request('CONFIG')
        if not (status['axis'] == axis and status['source'] == 1 and status['enabled']
                and status['state'] == 5 and status['fault'] == 0
                and status['calibrated'] and status['zero']):
            raise RuntimeError(f'Axis {axis} must be calibrated, zeroed and READY: {status}')
        if cfg.get('dual') != 1 or cfg.get('remote_arm') != 1:
            raise RuntimeError('Requires the new dual-axis remote_arm=1 firmware; physical S1 still works on older builds')
        if not math.isfinite(target) or not cfg['min_mdeg'] <= round(target*1000) <= cfg['max_mdeg']:
            raise ValueError(f'Axis {axis} target outside configured command range')


def arm_targets(clients, targets):
    """Use the SAME persistent clients as future POSITION/HEARTBEAT messages."""
    preflight(clients, targets)
    # Queue both targets before either ARM; application rechecks readiness at ARM.
    for client, target in zip(clients, targets):
        print(client.request('POSITION', round(target*1000)), flush=True)
    for client in clients:
        print(client.request('ARM'), flush=True)


def stop_clients(clients):
    for client in clients:
        try:
            print(client.request('DISABLE'), flush=True)
        except (OSError, RuntimeError, TimeoutError, ValueError):
            print('DISABLE not acknowledged; stop heartbeats, use S2 if needed.', flush=True)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--host', default='192.168.10.2')
    p.add_argument('--tilt-port', type=int, default=5005)
    p.add_argument('--pan-port', type=int, default=5006)
    p.add_argument('--tilt-position', type=float, required=True)
    p.add_argument('--pan-position', type=float, required=True)
    p.add_argument('--duration', type=float, default=120, help='Hold seconds after ARM')
    args = p.parse_args(argv)
    if not math.isfinite(args.duration) or args.duration <= 0:
        p.error('duration must be positive and finite')
    targets = (args.tilt_position, args.pan_position)
    clients = []
    attempted = False
    try:
        for port in (args.tilt_port, args.pan_port):
            clients.append(Client(args.host, port))
        preflight(clients, targets)
        print(f'Targets: tilt={targets[0]:g} deg, pan={targets[1]:g} deg.', flush=True)
        input('Press Enter to queue these targets and ARM BOTH motors. S2/Ctrl-C stops: ')
        # Recheck after an arbitrarily long keyboard wait before any motor command.
        preflight(clients, targets)
        attempted = True
        arm_targets(clients, targets)
        deadline = time.monotonic()+args.duration
        running = [False, False]
        while time.monotonic() < deadline:
            for axis, client in enumerate(clients):
                client.request('HEARTBEAT')
                status = client.request('STATUS')
                if status['fault'] or status['state'] not in (5, 6, 7):
                    raise RuntimeError(f'Axis {axis} stopped/faulted: {status}')
                running[axis] |= status['state'] == 7
                if running[axis] and status['state'] != 7:
                    raise RuntimeError(f'Axis {axis} inhibited; no automatic rearm')
                print(f"axis={axis} state={status['state']} position={status['position_mdeg']/1000:.2f} "
                      f"target={status['target_mdeg']/1000:.2f} fault={status['fault']}", flush=True)
            time.sleep(.1)
    finally:
        if attempted:
            stop_clients(clients)
        for client in clients:
            client.close()


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        print('Stopped by user.')
        raise SystemExit(130)
    except (OSError, RuntimeError, TimeoutError, ValueError, EOFError) as error:
        print(f'FAIL: {error}')
        raise SystemExit(1)
