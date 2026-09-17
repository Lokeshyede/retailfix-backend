import uuid
import time
import json
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from sqlalchemy import or_, and_, func

from database import get_db
import models
import schemas
from auth_utils import get_current_user, RoleChecker, CurrentUser
from websocket_manager import broadcast_event
import material_utils

router = APIRouter(
    prefix="/admin/materials",
    tags=["Admin Factory Material Master"],
    dependencies=[Depends(RoleChecker(["admin"]))]
)


def compute_material_usage_count(db: Session, mat: models.RawMaterial) -> int:
    """Calculate how many BOMs, production requirements, and transactions reference this material."""
    norm_key = mat.normalized_identity or material_utils.get_material_identity_key(mat.name, mat.specification or "", mat.unit or "pcs")
    
    # 1. Check production material requirements
    pmr_count = db.query(models.ProductionMaterialRequirement).filter(
        or_(
            models.ProductionMaterialRequirement.material_id == mat.id,
            and_(
                func.lower(func.trim(models.ProductionMaterialRequirement.material_name)) == material_utils.normalize_name(mat.name),
                func.lower(func.trim(models.ProductionMaterialRequirement.specification)) == material_utils.normalize_spec(mat.specification or "")
            )
        )
    ).count()

    # 2. Check Product BOMs (manufacturing_materials_json)
    bom_count = 0
    products = db.query(models.Product).filter(
        models.Product.manufacturing_materials_json.isnot(None),
        models.Product.manufacturing_materials_json != "[]"
    ).all()

    for p in products:
        try:
            items = json.loads(p.manufacturing_materials_json)
            for item in items:
                item_mat_id = item.get("material_id")
                if item_mat_id and item_mat_id == mat.id:
                    bom_count += 1
                    break
                
                desc = item.get("description", "")
                spec = item.get("specification", "")
                if not spec and desc:
                    p_name, p_spec = material_utils.parse_material_desc(desc)
                else:
                    p_name = desc
                    p_spec = spec

                item_unit = item.get("unit", "pcs")
                item_key = material_utils.get_material_identity_key(p_name, p_spec, item_unit)
                if item_key == norm_key:
                    bom_count += 1
                    break
        except Exception:
            continue

    # 3. Check inventory transactions and purchase requests
    tx_count = db.query(models.InventoryTransaction).filter(models.InventoryTransaction.material_id == mat.id).count()
    pr_count = db.query(models.PurchaseRequest).filter(models.PurchaseRequest.material_id == mat.id).count()

    return pmr_count + bom_count + tx_count + pr_count


def build_material_master_out(mat: models.RawMaterial, usage_count: int = 0) -> schemas.MaterialMasterOut:
    return schemas.MaterialMasterOut(
        id=mat.id,
        material_name=mat.name,
        specification=mat.specification or "",
        unit=mat.unit or "Pcs",
        description=mat.description or "",
        is_active=bool(mat.is_active if mat.is_active is not None else True),
        category=mat.category or "Components",
        material_code=mat.material_code or "",
        usage_count=usage_count,
        created_at=mat.created_at or 0,
        updated_at=mat.updated_at or 0
    )


@router.get("", response_model=List[schemas.MaterialMasterOut])
def list_material_masters(
    search: Optional[str] = None,
    status: Optional[str] = "all",  # all | active | inactive
    category: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user)
):
    query = db.query(models.RawMaterial)

    if status == "active":
        query = query.filter(models.RawMaterial.is_active == True)
    elif status == "inactive":
        query = query.filter(models.RawMaterial.is_active == False)

    if category and category != "all":
        query = query.filter(models.RawMaterial.category == category)

    if search and search.strip():
        s = f"%{search.strip()}%"
        query = query.filter(
            or_(
                models.RawMaterial.name.ilike(s),
                models.RawMaterial.specification.ilike(s),
                models.RawMaterial.material_code.ilike(s),
                models.RawMaterial.description.ilike(s)
            )
        )

    materials = query.order_by(models.RawMaterial.name.asc(), models.RawMaterial.specification.asc()).all()

    result = []
    for m in materials:
        usage = compute_material_usage_count(db, m)
        result.append(build_material_master_out(m, usage))
    return result


@router.post("", response_model=schemas.MaterialMasterOut, status_code=201)
def create_material_master(
    payload: schemas.MaterialMasterCreate,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user)
):
    name = (payload.material_name or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="Material Name is required.")

    unit = (payload.unit or "").strip()
    if not unit:
        raise HTTPException(status_code=400, detail="Unit is required.")

    spec = (payload.specification or "").strip()
    desc = (payload.description or "").strip()

    # Calculate normalized identity key
    norm_identity = material_utils.get_material_identity_key(name, spec, unit)

    # Check for duplicate material
    existing = db.query(models.RawMaterial).filter(
        models.RawMaterial.normalized_identity == norm_identity
    ).first()

    if not existing:
        # Fallback query for cases where normalized_identity may have been legacy-stored
        all_materials = db.query(models.RawMaterial).all()
        for m in all_materials:
            m_key = m.normalized_identity or material_utils.get_material_identity_key(m.name, m.specification or "", m.unit or "pcs")
            if m_key == norm_identity:
                existing = m
                break

    if existing:
        raise HTTPException(
            status_code=400,
            detail=f"A material with name '{name}', specification '{spec}', and unit '{unit}' already exists in Material Master."
        )

    now_ms = int(time.time() * 1000)
    # Generate unique material code
    count = db.query(models.RawMaterial).count() + 1
    material_code = f"MAT-{count:05d}"
    # Ensure code is unique
    while db.query(models.RawMaterial).filter(models.RawMaterial.material_code == material_code).first():
        count += 1
        material_code = f"MAT-{count:05d}"

    mat = models.RawMaterial(
        id=str(uuid.uuid4()),
        material_code=material_code,
        name=name,
        specification=spec,
        description=desc,
        category=payload.category or "Components",
        unit=unit,
        is_active=True if payload.is_active is None else payload.is_active,
        normalized_identity=norm_identity,
        current_stock=0.0,
        reserved_stock=0.0,
        minimum_level=10.0,
        reorder_quantity=50.0,
        unit_cost=0.0,
        location="Main Factory Warehouse",
        created_at=now_ms,
        updated_at=now_ms
    )
    db.add(mat)
    db.commit()
    db.refresh(mat)

    out = build_material_master_out(mat, 0)
    try:
        broadcast_event("material_master_created", out.model_dump())
    except Exception:
        pass

    return out


@router.get("/{material_id}", response_model=schemas.MaterialMasterOut)
def get_material_master(
    material_id: str,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user)
):
    mat = db.query(models.RawMaterial).filter(models.RawMaterial.id == material_id).first()
    if not mat:
        raise HTTPException(status_code=404, detail="Material not found in Material Master.")

    usage = compute_material_usage_count(db, mat)
    return build_material_master_out(mat, usage)


@router.put("/{material_id}", response_model=schemas.MaterialMasterOut)
def update_material_master(
    material_id: str,
    payload: schemas.MaterialMasterUpdate,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user)
):
    mat = db.query(models.RawMaterial).filter(models.RawMaterial.id == material_id).first()
    if not mat:
        raise HTTPException(status_code=404, detail="Material not found.")

    target_name = payload.material_name.strip() if payload.material_name is not None else mat.name
    target_spec = payload.specification.strip() if payload.specification is not None else (mat.specification or "")
    target_unit = payload.unit.strip() if payload.unit is not None else (mat.unit or "Pcs")

    if not target_name:
        raise HTTPException(status_code=400, detail="Material Name cannot be empty.")
    if not target_unit:
        raise HTTPException(status_code=400, detail="Unit cannot be empty.")

    target_identity = material_utils.get_material_identity_key(target_name, target_spec, target_unit)

    # Check if another material already has this normalized identity
    duplicate = db.query(models.RawMaterial).filter(
        models.RawMaterial.id != material_id,
        models.RawMaterial.normalized_identity == target_identity
    ).first()

    if not duplicate:
        all_materials = db.query(models.RawMaterial).filter(models.RawMaterial.id != material_id).all()
        for m in all_materials:
            m_key = m.normalized_identity or material_utils.get_material_identity_key(m.name, m.specification or "", m.unit or "pcs")
            if m_key == target_identity:
                duplicate = m
                break

    if duplicate:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot update: Another material with name '{target_name}', specification '{target_spec}', and unit '{target_unit}' already exists."
        )

    # Apply updates
    mat.name = target_name
    mat.specification = target_spec
    mat.unit = target_unit
    mat.normalized_identity = target_identity

    if payload.description is not None:
        mat.description = payload.description.strip()
    if payload.is_active is not None:
        mat.is_active = payload.is_active
    if payload.category is not None:
        mat.category = payload.category

    mat.updated_at = int(time.time() * 1000)
    db.commit()
    db.refresh(mat)

    usage = compute_material_usage_count(db, mat)
    out = build_material_master_out(mat, usage)
    try:
        broadcast_event("material_master_updated", out.model_dump())
    except Exception:
        pass

    return out


@router.patch("/{material_id}/status", response_model=schemas.MaterialMasterOut)
def toggle_material_status(
    material_id: str,
    is_active: bool = Query(..., description="Target active status (true or false)"),
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user)
):
    mat = db.query(models.RawMaterial).filter(models.RawMaterial.id == material_id).first()
    if not mat:
        raise HTTPException(status_code=404, detail="Material not found.")

    mat.is_active = is_active
    mat.updated_at = int(time.time() * 1000)
    db.commit()
    db.refresh(mat)

    usage = compute_material_usage_count(db, mat)
    out = build_material_master_out(mat, usage)
    try:
        broadcast_event("material_master_updated", out.model_dump())
    except Exception:
        pass

    return out


@router.delete("/{material_id}")
def delete_material_master(
    material_id: str,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user)
):
    """
    Safe delete rule:
    If referenced in Product BOM, Production Order, or Inventory, block hard delete and deactivate instead.
    If zero references, hard delete is permitted.
    """
    mat = db.query(models.RawMaterial).filter(models.RawMaterial.id == material_id).first()
    if not mat:
        raise HTTPException(status_code=404, detail="Material not found.")

    usage = compute_material_usage_count(db, mat)
    if usage > 0:
        # In use — Deactivate instead of hard deleting
        mat.is_active = False
        mat.updated_at = int(time.time() * 1000)
        db.commit()
        try:
            broadcast_event("material_master_updated", build_material_master_out(mat, usage).model_dump())
        except Exception:
            pass

        raise HTTPException(
            status_code=400,
            detail="This material is in use and cannot be deleted. You can deactivate it instead."
        )

    # Zero references — Safe to hard delete
    del_id = mat.id
    db.delete(mat)
    db.commit()

    try:
        broadcast_event("material_master_deleted", {"id": del_id})
    except Exception:
        pass

    return {"message": "Material deleted successfully", "id": del_id}
