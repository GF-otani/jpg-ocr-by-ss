let viewer,current=0,pageCount=0,project={regions:[],overrides:{}},mode='view',dragStart=null,activeId=null,pollTimer=null;
const $=s=>document.querySelector(s),COLORS=['#22c55e','#f97316','#06b6d4','#a855f7','#eab308','#ec4899'];
const status=t=>$('#status').textContent=t;
function appliesToPage(region, pageIndex = current) {
    // 内部ページ番号は0始まりなので、画面上のページ番号へ変換
    const pageNumber = pageIndex + 1;
    const scope = region.scope || 'all';

    if (scope === 'odd') {
        return pageNumber % 2 === 1;
    }

    if (scope === 'even') {
        return pageNumber % 2 === 0;
    }

    return true;
}
function effective(r,p=current){return project.overrides?.[String(p)]?.[r.id]||r}
function box(a,b){return new OpenSeadragon.Rect(Math.min(a.x,b.x),Math.min(a.y,b.y),Math.abs(a.x-b.x),Math.abs(a.y-b.y))}
function normalized(r){const item=viewer.world.getItemAt(0),ir=item.viewportToImageRectangle(r),s=item.getContentSize();return{x:ir.x/s.x,y:ir.y/s.y,width:ir.width/s.x,height:ir.height/s.y}}
function viewportRect(r){const item=viewer.world.getItemAt(0),s=item.getContentSize();return item.imageToViewportRectangle(r.x*s.x,r.y*s.y,r.width*s.x,r.height*s.y)}
function setMode(m){mode=m;document.body.classList.toggle('drawing',m==='add');document.body.classList.toggle('adjusting',m==='adjust');$('#mode').textContent=m==='add'?'新規範囲をドラッグ':m==='adjust'?'ページ別微調整':'閲覧モード';$('#adjust').textContent=m==='adjust'?'微調整を終了':'ページ微調整'}
function initViewer(url){if(viewer)viewer.destroy();viewer=OpenSeadragon({id:'viewer',prefixUrl:'https://cdn.jsdelivr.net/npm/openseadragon@5.0/build/openseadragon/images/',tileSources:{type:'image',url},showNavigator:false,gestureSettingsMouse:{clickToZoom:false}});viewer.addHandler('open',drawOverlays);viewer.addHandler('canvas-press',e=>{if(mode==='view')return;dragStart=viewer.viewport.pointFromPixel(e.position);e.preventDefaultAction=true});viewer.addHandler('canvas-drag',e=>{if(!dragStart||mode==='view')return;drawTemp(box(dragStart,viewer.viewport.pointFromPixel(e.position)));e.preventDefaultAction=true});viewer.addHandler('canvas-release',async e=>{if(!dragStart||mode==='view')return;const r=box(dragStart,viewer.viewport.pointFromPixel(e.position));dragStart=null;const n=normalized(r);if(n.width<.002||n.height<.002)return drawOverlays();if(mode==='add'){const id=crypto.randomUUID();
    project.regions.push({
    id,
    name: `範囲 ${project.regions.length + 1}`,
    order: project.regions.length + 1,
    scope: 'all',
    ...n
});
    activeId=id;setMode('view')}else{if(!activeId){status('右側で微調整対象を選択してください');return drawOverlays()}const activeRegion=project.regions.find(region=>region.id===activeId);if(!activeRegion||!appliesToPage(activeRegion,current)){status('選択した範囲は現在の画像には適用されません');return drawOverlays()}project.overrides[String(current)]??={};project.overrides[String(current)][activeId]=n}await save();renderRegions();drawOverlays();e.preventDefaultAction=true})}
function drawTemp(r){viewer.removeOverlay('temp');const el=document.createElement('div');el.id='temp';el.className='selection';el.style.setProperty('--color','#fff');viewer.addOverlay({element:el,location:r})}
function drawOverlays() {
    if (!viewer?.world?.getItemAt(0)) {
        return;
    }

    viewer.clearOverlays();

    const sorted = [...project.regions]
        .sort((a, b) => a.order - b.order);

    sorted
        .filter(region => appliesToPage(region, current))
        .forEach(region => {
            // 色は全範囲内の順番を基準にする
            const originalIndex = sorted.findIndex(
                item => item.id === region.id
            );

            const element = document.createElement('div');

            element.className = 'selection';
            element.style.setProperty(
                '--color',
                COLORS[originalIndex % COLORS.length]
            );

            element.innerHTML = `
                <span class="label">
                    ${region.order}. ${esc(region.name)}
                </span>
            `;

            element.onclick = () => {
                activeId = region.id;
                renderRegions();
            };

            viewer.addOverlay({
                element,
                location: viewportRect(
                    effective(region, current)
                )
            });
        });
}
async function loadPage(i){if(i<0||i>=pageCount)return;status(`画像 ${i+1}を読み込み中`);const p=await pywebview.api.get_page(i);current=i;initViewer(p.url);$('#page').textContent=`${i+1} / ${pageCount}`;renderRegions();status(`画像 ${i+1}: ${p.fileName}`)}
$('#open').onclick=async()=>{try{status('画像フォルダを読み込んでいます');const r=await pywebview.api.select_image_folder(project);if(r.cancelled)return status('フォルダ選択をキャンセルしました');pageCount=r.pageCount;project=r.project;current=0;activeId=null;project.regions.forEach(region=>{region.scope ||= 'all'});$('#batch').disabled=false;renderRegions();initViewer(r.page.url);$('#page').textContent=`1 / ${pageCount}`;let message=`${r.name} (${pageCount}画像)`;if(r.invalidImages?.length){message+=`、除外 ${r.invalidImages.length}件`}if(r.continuedRegionCount){message+=`、OCR範囲 ${r.continuedRegionCount}件を継続`}status(message)}catch(e){status(e.message)}};
$('#prev').onclick=()=>loadPage(current-1);$('#next').onclick=()=>loadPage(current+1);$('#add').onclick=()=>setMode('add');$('#adjust').onclick=()=>setMode(mode==='adjust'?'view':'adjust');
$('#reset').onclick=async()=>{delete project.overrides[String(current)];await save();drawOverlays();renderRegions();status('このページの補正を解除しました')};
function renderRegions() {
    const sorted = [...project.regions]
        .sort((a, b) => a.order - b.order);

    $('#regions').innerHTML = sorted.map((region, index) => {
        const scope = region.scope || 'all';

        const adjusted = Boolean(
            project.overrides?.[String(current)]?.[region.id]
        );

        const applicable = appliesToPage(region, current);

        let pageStatus;

        if (!applicable) {
            pageStatus = '現在のページには適用されません';
        } else if (adjusted) {
            pageStatus = 'このページは補正済み';
        } else {
            pageStatus = '共通座標を使用';
        }

        return `
            <div
                class="region ${activeId === region.id ? 'active' : ''}"
                style="--color:${COLORS[index % COLORS.length]}"
                data-id="${region.id}"
            >
                <div class="region-head">
                    <input
                        value="${esc(region.name)}"
                        data-name
                    >
                    <b>順序 ${region.order}</b>
                </div>

                <select data-scope>
                    <option
                        value="all"
                        ${scope === 'all' ? 'selected' : ''}
                    >
                        全ページに適用
                    </option>

                    <option
                        value="odd"
                        ${scope === 'odd' ? 'selected' : ''}
                    >
                        奇数ページのみに適用
                    </option>

                    <option
                        value="even"
                        ${scope === 'even' ? 'selected' : ''}
                    >
                        偶数ページのみに適用
                    </option>
                </select>

                <div class="muted">
                    ${pageStatus}
                </div>

                <div class="region-actions">
                    <button data-up>↑ 前へ</button>
                    <button data-down>↓ 後へ</button>
                    <button data-select>選択</button>
                    <button data-del class="danger">削除</button>
                </div>
            </div>
        `;
    }).join('') || `
        <p class="help">
            「＋ 範囲追加」から画像上をドラッグしてください。
        </p>
    `;

    document.querySelectorAll('.region').forEach(element => {
        const id = element.dataset.id;
        const region = project.regions.find(item => item.id === id);

        element.querySelector('[data-select]').onclick = () => {
            activeId = id;
            renderRegions();
            drawOverlays();
        };

        element.querySelector('[data-name]').onchange = async event => {
            region.name = event.target.value;
            await save();
            drawOverlays();
        };

        element.querySelector('[data-scope]').onchange = async event => {
            region.scope = event.target.value;

            // 適用対象外となったページの補正は削除する
            cleanupOverridesForRegion(region);

            await save();
            renderRegions();
            drawOverlays();

            status(
                `${region.name}の適用対象を変更しました`
            );
        };

        element.querySelector('[data-up]').onclick = () => {
            move(id, -1);
        };

        element.querySelector('[data-down]').onclick = () => {
            move(id, 1);
        };

        element.querySelector('[data-del]').onclick = async () => {
            project.regions = project.regions.filter(
                item => item.id !== id
            );

            Object.values(project.overrides).forEach(pageOverrides => {
                delete pageOverrides[id];
            });

            normalize();

            if (activeId === id) {
                activeId = null;
            }

            await save();
            renderRegions();
            drawOverlays();
        };
    });
}
async function move(id,d){const a=[...project.regions].sort((x,y)=>x.order-y.order),i=a.findIndex(x=>x.id===id),j=i+d;if(j<0||j>=a.length)return;[a[i],a[j]]=[a[j],a[i]];a.forEach((r,k)=>r.order=k+1);project.regions=a;await save();renderRegions();drawOverlays()}
function normalize(){project.regions.sort((a,b)=>a.order-b.order).forEach((r,i)=>r.order=i+1)}
async function save(){await pywebview.api.save_project(project)}
$('#batch').onclick=async()=>{try{$('#batch').disabled=true;const s=await pywebview.api.start_batch_ocr(project);status(s.message);$('#batchResult').textContent='OCRを開始しました';pollTimer=setInterval(pollBatch,500)}catch(e){status(e.message);$('#batch').disabled=false}};
async function pollBatch(){const s=await pywebview.api.get_batch_status();status(s.message);$('#batchResult').textContent=`${s.completed}/${s.total}\n${s.xmlPath||'処理中'}`+(s.errors.length?`\nエラー ${s.errors.length}件`:'');if(!s.running){clearInterval(pollTimer);pollTimer=null;$('#batch').disabled=false}}
$('#folder').onclick=()=>pywebview.api.open_result_folder();function esc(s){return String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
function cleanupOverridesForRegion(region) {
    const overrides = project.overrides || {};

    Object.keys(overrides).forEach(pageIndexText => {
        const pageIndex = Number(pageIndexText);

        if (!appliesToPage(region, pageIndex)) {
            delete overrides[pageIndexText][region.id];
        }

        // 空になったページ補正も削除する
        if (
            overrides[pageIndexText] &&
            Object.keys(overrides[pageIndexText]).length === 0
        ) {
            delete overrides[pageIndexText];
        }
    });
}