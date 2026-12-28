import { useQueryClient } from "@tanstack/react-query";
import type { SyntheticEvent } from "react";
import { useCallback, useRef, useState } from "react";
import { Link, useNavigate } from "react-router";
import type { Me } from "../../api/http";
import { api } from "../../api/http";
import { ME_KEY, useMe } from "../../app/useMe";
import { SelectField } from "../../components/forms";
import { BrushIcon } from "../../components/icons";
import { Button, Card, EmptyState, Notice, TextField, buttonClass } from "../../components/ui";
import type { Brand } from "../../features/brand/draft";
import { dropBrand, readBrand } from "../../features/brand/draft";
import { PACKS } from "../../features/brand/packs";
import type { Progress } from "../../features/brand/save";
import { saveBrand } from "../../features/brand/save";
import { drawPack, lookOf } from "../../features/brand/starter";
import { brandKey, designsKey } from "../../features/designs/queries";
import { creatableTypes, rememberOrg } from "../../features/organizations/labels";
import { messageFor, organizationLimitMessage } from "../../lib/messages";
import { Picture } from "../tools/Picture";
import { ReadyPicture } from "./ReadyDesigns";

/** `/start/save`: the brand made on `/start` moves into the person's account. */
export function SaveBrandPage() {
  const { data: me } = useMe();
  const [brand] = useState(readBrand);
  if (!me) return null;
  if (!brand?.name.trim()) {
    return (
      <Card>
        <EmptyState
          icon={<BrushIcon size={22} />}
          title="مفيش براند مستني الحفظ"
          text="لو خلصت براندك على جهاز تاني، احفظه من هناك. أو ابدأ واحد جديد دلوقتي."
          action={<Link to="/start" className={buttonClass()}>شكّل براندك</Link>}
        />
      </Card>
    );
  }
  return <Save me={me} brand={brand} />;
}

function Save({ me, brand }: { me: Me; brand: Brand }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const progress = useRef<Progress>({});
  const orgs = me.memberships.filter((m) => m.organization.type === "buyer" && m.role !== "viewer").map((m) => m.organization);
  const [chosen, setChosen] = useState(orgs[0]?.id ?? "");
  const [name, setName] = useState(brand.name.trim());
  const [saving, setSaving] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  const draw = useCallback((ctx: CanvasRenderingContext2D, w: number, h: number) => { drawPack(ctx, w, h, lookOf(brand), brand.pack); }, [brand]);
  // Creating it below refreshes `/v1/me` first: the form stays as it was.
  const [none] = useState(orgs.length === 0);
  const canCreate = !me.staff && creatableTypes(me.memberships).includes("buyer");

  const submit = async (e: SyntheticEvent) => {
    e.preventDefault();
    setSaving(true);
    setFailure(null);
    try {
      const saved = progress.current;
      if (none && !saved.orgId) saved.orgId = (await api.organizations.create({ type: "buyer", name: name.trim() })).organization.id;
      const orgId = saved.orgId ?? chosen;
      const designId = await saveBrand(orgId, brand, saved);
      if (none) await queryClient.invalidateQueries({ queryKey: ME_KEY });
      rememberOrg(orgId);
      void queryClient.invalidateQueries({ queryKey: designsKey(orgId) });
      void queryClient.invalidateQueries({ queryKey: brandKey(orgId) });
      dropBrand();
      await navigate(`/o/${orgId}/tools/designs/${designId}`, { replace: true, ...(brand.quantity === null ? {} : { state: { ask: { quantity: brand.quantity, shape: PACKS[brand.pack].name, picture: saved.picture } } }) });
    } catch (err) {
      setFailure(organizationLimitMessage(err) ?? messageFor(err));
      setSaving(false);
    }
  };

  if (none && !canCreate && !saving) {
    return (
      <Notice tone="error">حسابك مش حساب مشتري، فمش هينفع تحفظ البراند فيه. سجّل بحساب مشتري عشان تطلب التغليف.</Notice>
    );
  }
  return (
    <div className="mx-auto flex w-full max-w-xl flex-col gap-5">
      <div className="flex flex-col gap-1">
        <h1 className="text-headline font-bold">براندك جاهز يا {me.user.name.trim().split(/\s+/)[0]}</h1>
        <p className="text-body text-on-surface-variant">
          هنحفظ التصميم في Studio، والألوان والخط واللوجو في هوية منشأتك.{brand.quantity === null ? " وبعدها يفتحلك عشان تعدّل فيه بنفسك." : " وبعدها تكمّل طلب عرض السعر."}
        </p>
      </div>
      <Card className="p-6">
        <form noValidate onSubmit={(e) => void submit(e)} className="flex flex-col gap-5">
          {brand.ready ? (
            <ReadyPicture code={brand.ready} look={lookOf(brand)} fonts={0} className="aspect-[4/3] w-full overflow-hidden rounded-card" />
          ) : (
            <Picture label={`براند ${brand.name.trim()} على التغليف`} draw={draw} className="h-64 w-full overflow-hidden rounded-card" />
          )}
          {failure && <Notice tone="error">{failure}</Notice>}
          {none && <TextField label="اسم المنشأة" autoComplete="organization" maxLength={100} value={name} disabled={saving} onChange={(e) => { setName(e.currentTarget.value); }} />}
          {orgs.length > 1 && !none && (
            <SelectField label="احفظه في" value={chosen} disabled={saving} onChange={(e) => { progress.current = {}; setChosen(e.currentTarget.value); }}>
              {orgs.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
            </SelectField>
          )}
          <Button type="submit" block loading={saving} disabled={none && !name.trim()} className="h-12">
            {brand.quantity === null ? "احفظ وعدّل فيه" : "احفظ وكمّل طلب السعر"}
          </Button>
          <Link to="/start" className={buttonClass("ghost", true)}>ارجع عدّل فيه</Link>
        </form>
      </Card>
    </div>
  );
}
