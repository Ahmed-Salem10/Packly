import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { Gallery } from "../../api/http";
import { api } from "../../api/http";
import { FileDropzone } from "../../components/FileDropzone";
import { TrashIcon } from "../../components/icons";
import { Button, Card, Notice } from "../../components/ui";
import { factoryKey, galleryKey, useFactoryProfile, useGallery } from "../../features/factory/queries";
import { ProtectedImage } from "../../features/files/ProtectedImage";
import { IMAGE_TYPES } from "../../features/files/upload";
import { messageFor } from "../../lib/messages";
import { useOrgDetail } from "../organizations/OrgLayout";
import { FactoryOnly, isStale, LoadError, LoadingCard, PageTitle } from "./common";

export const GALLERY_MAX = 20;

export function FactoryGalleryPage() {
  return (
    <FactoryOnly>
      <GalleryScreen />
    </FactoryOnly>
  );
}

function GalleryScreen() {
  const { organization: org, role } = useOrgDetail();
  const profile = useFactoryProfile(org.id);
  const gallery = useGallery(org.id, profile.data != null);
  if (profile.isPending) return <LoadingCard label="جارٍ تحميل المعرض" />;
  if (profile.isError) return <LoadError error={profile.error} onRetry={() => void profile.refetch()} />;
  return (
    <div className="flex max-w-4xl flex-col gap-6">
      <PageTitle title="معرض الصور" description="صور منتجاتك ومصنعك. الصور بصيغة PNG أو JPEG فقط، حتى 10 ميجابايت للصورة." />
      <Notice tone="info">
        هذه الصور يراها المشترون في صفحة مصنعك. أزل أي صورة لا تريد ظهورها، ولا تضف صوراً فيها رقم هاتف أو شغل عميل لا يوافق على نشره.
      </Notice>
      {!profile.data ? (
        <Notice tone="info">احفظ البيانات الأساسية في ملف المصنع أولاً، ثم أضف الصور.</Notice>
      ) : gallery.isPending ? (
        <LoadingCard label="جارٍ تحميل المعرض" />
      ) : gallery.isError ? (
        <LoadError error={gallery.error} onRetry={() => void gallery.refetch()} />
      ) : (
        <Editor orgId={org.id} gallery={gallery.data} canEdit={role !== "viewer"} />
      )}
    </div>
  );
}

function Editor({ orgId, gallery, canEdit }: { orgId: string; gallery: Gallery; canEdit: boolean }) {
  const queryClient = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{ tone: "error" | "success"; text: string } | null>(null);
  const ids = gallery.items.map((i) => i.file_id);

  const save = async (next: string[], success: string) => {
    setBusy(true);
    try {
      const saved = await api.factory.saveGallery(orgId, gallery.version, next);
      queryClient.setQueryData(galleryKey(orgId), saved);
      await queryClient.invalidateQueries({ queryKey: [...factoryKey(orgId), "overview"] });
      setNotice({ tone: "success", text: success });
    } catch (e) {
      setNotice({ tone: "error", text: messageFor(e) });
      if (isStale(e)) await queryClient.invalidateQueries({ queryKey: galleryKey(orgId) });
    } finally {
      setBusy(false);
    }
  };

  const upload = async (files: File[]) => {
    setNotice(null);
    setBusy(true);
    const added: string[] = [];
    try {
      for (const file of files.slice(0, GALLERY_MAX - ids.length)) {
        added.push((await api.files.upload(orgId, file, "gallery")).id);
      }
    } catch (e) {
      setNotice({ tone: "error", text: messageFor(e) });
    } finally {
      setBusy(false);
    }
    if (added.length > 0) await save([...ids, ...added], added.length === 1 ? "أُضيفت الصورة." : "أُضيفت الصور.");
  };

  const move = (index: number, by: -1 | 1) => {
    const next = [...ids];
    const [item] = next.splice(index, 1);
    if (item === undefined) return;
    next.splice(index + by, 0, item);
    void save(next, "تم تغيير الترتيب.");
  };

  return (
    <div className="flex flex-col gap-4">
      {notice && <Notice tone={notice.tone}>{notice.text}</Notice>}
      {canEdit && ids.length < GALLERY_MAX && (
        <FileDropzone
          label="أضف صوراً"
          hint={`PNG أو JPEG. ${String(ids.length)} من ${String(GALLERY_MAX)} صورة.`}
          types={IMAGE_TYPES}
          multiple
          busy={busy}
          onFiles={(f) => void upload(f)}
          onRejected={(text) => {
            setNotice({ tone: "error", text });
          }}
        />
      )}
      {ids.length >= GALLERY_MAX && <Notice tone="info">وصل المعرض إلى الحد الأقصى ({GALLERY_MAX} صورة).</Notice>}
      {gallery.items.length === 0 ? (
        <Card className="p-6 text-center">
          <p className="text-body text-on-surface-variant">لا توجد صور بعد. صورة واحدة على الأقل تجعل ملفك أوضح للمشترين.</p>
        </Card>
      ) : (
        <ol className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3" aria-label="صور المعرض بالترتيب">
          {gallery.items.map((item, i) => (
            <li key={item.file_id}>
              <Card className="flex flex-col overflow-hidden">
                <ProtectedImage orgId={orgId} fileId={item.file_id} alt={item.filename} className="aspect-[4/3] w-full object-cover" />
                <div className="flex flex-col gap-2 p-3">
                  <span className="truncate text-body-sm" title={item.filename}>
                    {i + 1}. {item.filename}
                  </span>
                  {canEdit && (
                    <div className="flex flex-wrap gap-2">
                      <Button variant="secondary" className="h-9 px-3" disabled={busy || i === 0} onClick={() => {
                        move(i, -1);
                      }}>
                        تقديم<span className="sr-only">: {item.filename}</span>
                      </Button>
                      <Button variant="secondary" className="h-9 px-3" disabled={busy || i === ids.length - 1} onClick={() => {
                        move(i, 1);
                      }}>
                        تأخير<span className="sr-only">: {item.filename}</span>
                      </Button>
                      <Button
                        variant="danger"
                        className="h-9 px-3"
                        disabled={busy}
                        onClick={() => void save(ids.filter((id) => id !== item.file_id), "أُزيلت الصورة من المعرض.")}
                      >
                        <TrashIcon size={16} />
                        إزالة<span className="sr-only">: {item.filename}</span>
                      </Button>
                    </div>
                  )}
                </div>
              </Card>
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}
