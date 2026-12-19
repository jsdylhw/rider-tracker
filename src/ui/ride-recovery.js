export function showRideRecovery({ session }) {
    const dialog = document.createElement("dialog");
    dialog.className = "ride-recovery";
    dialog.setAttribute("aria-labelledby", "ride-recovery-title");
    dialog.innerHTML = `<form method="dialog">
        <h2 id="ride-recovery-title">发现未完成的骑行</h2>
        <p></p>
        <p>恢复后，请确认设备和训练模式，再进入骑行界面点击“继续骑行”。离线时间不计入训练。</p>
        <div>
            <button class="btn primary" value="resume" autofocus>恢复进度</button>
            <button class="btn ghost" value="later">稍后处理</button>
            <button class="btn ghost" value="discard">放弃进度</button>
        </div>
    </form>`;
    const { elapsedSeconds, distanceKm } = session.summary.metrics.ride;
    dialog.querySelector("p").textContent = `${new Date(session.startedAt).toLocaleString()} 开始 · 已骑 ${Math.floor(elapsedSeconds / 60)} 分 ${Math.floor(elapsedSeconds % 60)} 秒 · ${distanceKm.toFixed(2)} km`;
    document.body.append(dialog);
    return new Promise(resolve => {
        dialog.onclose = () => {
            dialog.remove();
            resolve(dialog.returnValue);
        };
        dialog.showModal();
    });
}
