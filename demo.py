import pygame
import numpy as np
import heapq
import math
import random

pygame.init()

# ═══════════════════════════════════════════════════════════
#   AUTONOMOUS MARS EXPLORER — Space Tech Hackathon 2026
#   Drone-Rover Symbiosis Demo
# ═══════════════════════════════════════════════════════════

W, H   = 1360, 790
COLS   = 82
ROWS   = 48
CS     = 15          # cell size px
GX, GY = 12, 72     # grid offset

screen = pygame.display.set_mode((W, H))
pygame.display.set_caption("Autonomous Mars Rover — Drone Scout Demo")
clock  = pygame.time.Clock()
FPS    = 60

font_big = pygame.font.SysFont("consolas", 20, bold=True)
font_med = pygame.font.SysFont("consolas", 15)
font_sm  = pygame.font.SysFont("consolas", 12)

# ── Colors ──────────────────────────────────────────────────
C_BG      = (10,  7,  5)
C_PANEL   = (16, 11,  8)
C_UNKNOWN = (19, 13,  9)
C_GRID    = (32, 22, 15)
C_OBS     = (40, 30, 22)

TRAMP = [   # terrain elevation color ramp (low → high)
    ( 68,  26,  8),
    (118,  50, 18),
    (162,  75, 30),
    (190, 103, 44),
    (203, 132, 62),
    (196, 155, 92),
    (208, 185,138),
]

C_OPEN_CLR  = (255, 212, 42)
C_CLOSE_CLR = (165,  88, 18)
C_PATH_CLR  = ( 52, 248,108)
C_SCAN_CLR  = (255, 192, 65)
C_TEXT      = (212, 172,122)
C_DIM       = (105,  78, 50)
C_HI        = (255, 218,155)

# ── Phases ──────────────────────────────────────────────────
P_INTRO, P_LAUNCH, P_SCAN, P_DOCK, P_PROCESS, P_ASTAR, P_DRIVE, P_DONE = range(8)

LABELS = [
    "AWAITING MISSION UPLINK  --  PRESS SPACE TO BEGIN",
    "DEPLOYING SCOUT DRONE",
    "AERIAL TERRAIN SCAN IN PROGRESS",
    "DRONE RETURNING TO ROVER BASE",
    "PROCESSING TERRAIN DATA",
    "COMPUTING OPTIMAL ROUTE  (A* PATHFINDING)",
    "EXECUTING AUTONOMOUS ROUTE",
    "MISSION COMPLETE  --  TRANSMITTING DATA TO EARTH",
]


# ── Terrain ─────────────────────────────────────────────────
def make_terrain(cols, rows, seed=7):
    rng = np.random.default_rng(seed)
    h = rng.random((rows, cols)).astype(np.float64)
    for _ in range(9):
        p = np.pad(h, 1, mode='edge')
        h = (p[:-2,:-2]+p[:-2,1:-1]+p[:-2,2:] +
             p[1:-1,:-2]+p[1:-1,1:-1]+p[1:-1,2:] +
             p[2:,:-2] +p[2:,1:-1] +p[2:,2:]) / 9.0
    return h


def make_obs(h, cols, rows):
    obs = ((h > 0.83) | (h < 0.12)).copy()
    rng = random.Random(42)
    for _ in range(28):
        r0 = rng.randint(4, rows - 5)
        c0 = rng.randint(8, cols - 8)
        sz = rng.randint(1, 3)
        for dr in range(-sz, sz + 1):
            for dc in range(-sz, sz + 1):
                nr, nc = r0 + dr, c0 + dc
                if 0 <= nr < rows and 0 <= nc < cols:
                    obs[nr, nc] = True
    return obs


def tcol(v):
    v = float(np.clip(v, 0, 1))
    idx = v * (len(TRAMP) - 1)
    lo  = int(idx)
    hi  = min(lo + 1, len(TRAMP) - 1)
    t   = idx - lo
    return tuple(int(TRAMP[lo][i] * (1 - t) + TRAMP[hi][i] * t) for i in range(3))


def blend(a, b, t):
    t = max(0.0, min(1.0, t))
    return tuple(int(a[i] * (1 - t) + b[i] * t) for i in range(3))


# ── A* ──────────────────────────────────────────────────────
def run_astar(h, obs, start, goal, rows, cols):
    def heur(n):
        return math.hypot(n[0] - goal[0], n[1] - goal[1])

    def edge_cost(a, b):
        diag = 1.414 if abs(a[0]-b[0]) + abs(a[1]-b[1]) == 2 else 1.0
        return diag + abs(float(h[b]) - float(h[a])) * 6.0

    def nbrs(r, c):
        for dr, dc in ((-1,0),(1,0),(0,-1),(0,1),(-1,-1),(-1,1),(1,-1),(1,1)):
            nr, nc = r + dr, c + dc
            if 0 <= nr < rows and 0 <= nc < cols and not obs[nr, nc]:
                yield (nr, nc)

    heap = [(0.0, start)]
    came = {start: None}
    g    = {start: 0.0}
    vis  = []

    while heap:
        _, cur = heapq.heappop(heap)
        vis.append(('C', cur))
        if cur == goal:
            path, n = [], goal
            while n is not None:
                path.append(n)
                n = came[n]
            return path[::-1], vis
        for nb in nbrs(*cur):
            ng = g[cur] + edge_cost(cur, nb)
            if nb not in g or ng < g[nb]:
                g[nb]    = ng
                came[nb] = cur
                heapq.heappush(heap, (ng + heur(nb), nb))
                vis.append(('O', nb))

    return [], vis


# ── Drone path ──────────────────────────────────────────────
def drone_sweep(rover, goal_c, cols, rows):
    r0, c0 = rover
    c1     = min(goal_c + 6, cols - 4)
    pts    = [(r0, c0)]
    top    = max(3, r0 - rows // 3)
    bottom = min(rows - 4, r0 + rows // 3)
    lr     = True
    for r in range(top, bottom, 5):
        pts.append((r, c0 + 4 if lr else c1))
        pts.append((r, c1     if lr else c0 + 4))
        lr = not lr
    pts.append((r0, c0))
    return pts


def interp_pts(wpts, sps=20):
    out = []
    for i in range(len(wpts) - 1):
        r0, c0 = wpts[i]
        r1, c1 = wpts[i + 1]
        for t in range(sps):
            f = t / sps
            out.append((r0 + (r1 - r0) * f, c0 + (c1 - c0) * f))
    out.append(wpts[-1])
    return out


# ── Draw helpers ────────────────────────────────────────────
def cxy(r, c):
    return (GX + int(c) * CS + CS // 2, GY + int(r) * CS + CS // 2)


def draw_rover(surf, r, c):
    x = int(GX + c * CS + CS / 2)
    y = int(GY + r * CS + CS / 2)
    pygame.draw.rect(surf, (85, 145, 210), (x-11, y-6, 22, 12), border_radius=3)
    for wx in (-8, 8):
        pygame.draw.rect(surf, (50, 90, 140), (x+wx-3, y+5,  6, 5))
        pygame.draw.rect(surf, (50, 90, 140), (x+wx-3, y-10, 6, 5))
    pygame.draw.line(surf, (120, 170, 220), (x, y-6), (x+6, y-14), 2)
    pygame.draw.circle(surf, (200, 220, 240), (x+6, y-14), 2)


def draw_drone(surf, r, c):
    x = int(GX + c * CS + CS / 2)
    y = int(GY + r * CS + CS / 2)
    for dx, dy in ((-9,-9),(9,-9),(-9,9),(9,9)):
        pygame.draw.line(surf, (150, 170, 190), (x, y), (x+dx, y+dy), 2)
        pygame.draw.circle(surf, (210, 225, 240), (x+dx, y+dy), 3)
    pygame.draw.rect(surf, (200, 215, 235), (x-4, y-4, 8, 8), border_radius=2)


def draw_flag(surf, r, c):
    x, y = cxy(r, c)
    pygame.draw.line(surf, (190, 170, 150), (x, y+9), (x, y-14), 2)
    pygame.draw.polygon(surf, (240, 55, 55), [(x, y-14), (x+11, y-9), (x, y-4)])
    pygame.draw.circle(surf, (240, 55, 55), (x, y), 6, 2)


# ── Main ────────────────────────────────────────────────────
def main():
    terrain = make_terrain(COLS, ROWS)
    obs     = make_obs(terrain, COLS, ROWS)

    start  = (ROWS // 2, 4)
    goal_r = max(5, min(ROWS - 6, ROWS // 2 + random.randint(-10, 10)))
    goal   = (goal_r, COLS - 10)

    # clear start & goal area
    for pos in (start, goal):
        for dr in range(-3, 4):
            for dc in range(-3, 4):
                r, c = pos[0]+dr, pos[1]+dc
                if 0 <= r < ROWS and 0 <= c < COLS:
                    obs[r, c] = False

    known = np.zeros((ROWS, COLS), bool)
    glow  = np.zeros((ROWS, COLS), float)

    # rover sees a small area at start
    for dr in range(-4, 5):
        for dc in range(-4, 5):
            r, c = start[0]+dr, start[1]+dc
            if 0 <= r < ROWS and 0 <= c < COLS:
                known[r, c] = True

    SRAD   = 7   # drone scan radius in cells
    d_wpts = drone_sweep(start, goal[1], COLS, ROWS)
    d_smth = interp_pts(d_wpts)
    d_idx  = 0
    d_pos  = [float(start[0]), float(start[1])]

    a_vis   = []
    a_idx   = 0
    a_open  = set()
    a_close = set()
    f_path  = []
    p_show  = 0

    rv_pos  = [float(start[0]), float(start[1])]
    rv_pidx = 0

    phase = P_INTRO
    timer = 0
    dot_t = 0

    running = True
    while running:
        dt     = clock.tick(FPS)
        timer += dt
        dot_t += dt

        for e in pygame.event.get():
            if e.type == pygame.QUIT:
                running = False
            if e.type == pygame.KEYDOWN:
                if e.key == pygame.K_ESCAPE:
                    running = False
                if e.key == pygame.K_SPACE and phase == P_INTRO:
                    phase = P_LAUNCH
                    timer = 0

        # ── phase logic ────────────────────────────────────
        if phase == P_LAUNCH and timer > 700:
            phase = P_SCAN
            timer = 0

        elif phase == P_SCAN:
            if d_idx < len(d_smth):
                dp = d_smth[d_idx]
                d_pos[:] = dp
                ri, ci   = int(dp[0]), int(dp[1])
                for dr in range(-SRAD, SRAD + 1):
                    for dc in range(-SRAD, SRAD + 1):
                        if dr*dr + dc*dc <= SRAD*SRAD:
                            nr, nc = ri+dr, ci+dc
                            if 0 <= nr < ROWS and 0 <= nc < COLS:
                                if not known[nr, nc]:
                                    known[nr, nc] = True
                                    glow[nr, nc]  = 1.0
                d_idx += 1
            else:
                phase = P_DOCK
                timer = 0

        elif phase == P_DOCK:
            # animate drone flying back to rover
            tr, tc = float(start[0]), float(start[1])
            dr   = tr - d_pos[0]
            dc   = tc - d_pos[1]
            dist = math.hypot(dr, dc)
            if dist > 0.4:
                spd = 0.6
                d_pos[0] += dr / dist * spd
                d_pos[1] += dc / dist * spd
            else:
                d_pos[:] = [tr, tc]
                if timer > 400:
                    phase = P_PROCESS
                    timer = 0

        elif phase == P_PROCESS and timer > 1400:
            path, vis = run_astar(terrain, obs, start, goal, ROWS, COLS)
            f_path = path
            a_vis  = vis
            phase  = P_ASTAR
            timer  = 0

        elif phase == P_ASTAR:
            for _ in range(14):
                if a_idx < len(a_vis):
                    act, cell = a_vis[a_idx]
                    if act == 'O':
                        a_open.add(cell)
                    else:
                        a_open.discard(cell)
                        a_close.add(cell)
                    a_idx += 1
                else:
                    p_show = min(p_show + 3, len(f_path))
                    if p_show >= len(f_path):
                        phase = P_DRIVE
                        timer = 0
                    break

        elif phase == P_DRIVE:
            spd = 0.08
            if rv_pidx < len(f_path) - 1:
                tr, tc = f_path[rv_pidx + 1]
                dr   = tr - rv_pos[0]
                dc   = tc - rv_pos[1]
                dist = math.hypot(dr, dc)
                if dist < spd:
                    rv_pos[:] = [float(tr), float(tc)]
                    rv_pidx  += 1
                else:
                    rv_pos[0] += dr / dist * spd
                    rv_pos[1] += dc / dist * spd
            else:
                phase = P_DONE
                timer = 0

        glow *= 0.974   # fade scan glow

        # ── render ─────────────────────────────────────────
        screen.fill(C_BG)

        for r in range(ROWS):
            for c in range(COLS):
                rect = pygame.Rect(GX + c*CS, GY + r*CS, CS, CS)

                if not known[r, c]:
                    pygame.draw.rect(screen, C_UNKNOWN, rect)
                    pygame.draw.rect(screen, (30, 20, 14), rect, 1)
                    continue

                col = C_OBS if obs[r, c] else tcol(float(terrain[r, c]))

                if not obs[r, c] and phase in (P_ASTAR, P_DRIVE, P_DONE):
                    if (r, c) in a_close:
                        col = blend(col, C_CLOSE_CLR, 0.5)
                    if (r, c) in a_open:
                        col = blend(col, C_OPEN_CLR, 0.65)

                if glow[r, c] > 0.01:
                    col = blend(col, C_SCAN_CLR, float(glow[r, c]) * 0.65)

                pygame.draw.rect(screen, col, rect)
                pygame.draw.rect(screen, C_GRID, rect, 1)

        # path line
        if f_path and phase in (P_ASTAR, P_DRIVE, P_DONE):
            n = min(p_show, len(f_path))
            if n > 1:
                pts = [cxy(*f_path[i]) for i in range(n)]
                pygame.draw.lines(screen, C_PATH_CLR, False, pts, 3)
                for p in pts:
                    pygame.draw.circle(screen, C_PATH_CLR, p, 3)

        # drone scan ring
        if phase == P_SCAN:
            sx = int(GX + d_pos[1] * CS + CS / 2)
            sy = int(GY + d_pos[0] * CS + CS / 2)
            rp = int(SRAD * CS * (1.0 + 0.15 * math.sin(timer * 0.012)))
            ss = pygame.Surface((rp*2+4, rp*2+4), pygame.SRCALPHA)
            pygame.draw.circle(ss, (255, 192, 65,  35), (rp+2, rp+2), rp)
            pygame.draw.circle(ss, (255, 192, 65, 130), (rp+2, rp+2), rp, 2)
            screen.blit(ss, (sx - rp - 2, sy - rp - 2))

        draw_flag(screen, *goal)
        draw_rover(screen, rv_pos[0], rv_pos[1])

        if phase in (P_LAUNCH, P_SCAN, P_DOCK):
            draw_drone(screen, d_pos[0], d_pos[1])

        # ── UI panel ───────────────────────────────────────
        pygame.draw.rect(screen, C_PANEL, (0, 0, W, GY - 2))
        pygame.draw.line(screen, (55, 38, 24), (0, GY - 2), (W, GY - 2), 1)

        title = font_big.render(
            "  AUTONOMOUS MARS EXPLORER  |  DRONE-ROVER SYMBIOSIS SYSTEM  ",
            True, C_HI)
        screen.blit(title, (W // 2 - title.get_width() // 2, 7))

        dots = "." * ((dot_t // 500) % 4) if phase not in (P_INTRO, P_DONE) else ""
        lbl  = font_med.render(f">  {LABELS[phase]}{dots}", True, C_TEXT)
        screen.blit(lbl, (18, 40))

        # right-side info
        if phase == P_ASTAR:
            info = f"nodes explored: {len(a_close)}"
        elif phase == P_DRIVE:
            pct  = int(rv_pidx / max(1, len(f_path) - 1) * 100)
            info = f"route: {pct}%  |  path: {len(f_path)} cells"
        elif phase == P_DONE:
            info = f"path: {len(f_path)} cells  |  0 Earth commands issued"
        else:
            info = ""

        if info:
            i_s = font_sm.render(info, True, C_DIM)
            screen.blit(i_s, (W - i_s.get_width() - 18, 44))

        pygame.display.flip()

    pygame.quit()


if __name__ == "__main__":
    main()
