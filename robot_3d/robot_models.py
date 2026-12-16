"""Configurable 3D chains, with one unrestricted revolute DOF per joint.

The tutorial chain has a vertical unit first link and a yaw joint at its base.
Every subsequent joint pitches its link relative to the preceding link.
General arms are specified using standard or modified DH parameters. A Franka
Panda JSON example is supplied, but nothing in the quantum search depends on
the robot manufacturer. Angles are radians; geometric quantities share the
length units of the specification (metres in the Panda example).
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import math
from pathlib import Path

import numpy as np


def rotation(axis: str, angle: float) -> np.ndarray:
    """Right-handed active rotation, used with column coordinate vectors."""
    c, s = math.cos(angle), math.sin(angle)
    if axis == "x":
        return np.array([[1,0,0],[0,c,-s],[0,s,c]], dtype=float)
    if axis == "y":
        return np.array([[c,0,s],[0,1,0],[-s,0,c]], dtype=float)
    if axis == "z":
        return np.array([[c,-s,0],[s,c,0],[0,0,1]], dtype=float)
    raise ValueError("Rotation axis must be x, y or z")


def fixed_transform(xyz=(0,0,0), rpy_deg=(0,0,0)) -> np.ndarray:
    """Fixed placement: T(xyz) Rz(yaw) Ry(pitch) Rx(roll). No added DOF."""
    xyz, rpy = np.asarray(xyz, dtype=float), np.asarray(rpy_deg, dtype=float)
    if xyz.shape != (3,) or rpy.shape != (3,) or not np.isfinite(np.r_[xyz,rpy]).all():
        raise ValueError("Fixed xyz and roll/pitch/yaw must each contain three finite values")
    roll, pitch, yaw = np.radians(rpy)
    t = np.eye(4)
    t[:3,:3] = rotation("z",yaw) @ rotation("y",pitch) @ rotation("x",roll)
    t[:3,3] = xyz
    return t


@dataclass(frozen=True)
class RobotSpec:
    """Immutable serial geometry; all DOFs are single-axis revolute angles.

    DH row order: (a, d, alpha_deg, angle_offset_deg). The modified convention
    is Tx(a) Rx(alpha) Rz(q+offset) Tz(d); the standard convention is
    Rz(q+offset) Tz(d) Tx(a) Rx(alpha). Do not mix their parameter tables.
    """
    name: str = "Unit yaw/pitch arm"
    kind: str = "yaw_pitch"
    lengths: tuple[float,...] = (1.0,1.0)
    rows: tuple[tuple[float,float,float,float],...] = ()
    convention: str = "modified"
    base_xyz: tuple[float,float,float] = (0.0,0.0,0.0)
    base_rpy_deg: tuple[float,float,float] = (0.0,0.0,0.0)
    tool_xyz: tuple[float,float,float] = (0.0,0.0,0.0)
    tool_rpy_deg: tuple[float,float,float] = (0.0,0.0,0.0)

    def __post_init__(self):
        if self.kind not in ("yaw_pitch","dh"):
            raise ValueError("Robot kind must be yaw_pitch or dh")
        if self.kind == "yaw_pitch":
            if not self.lengths or not np.isfinite(self.lengths).all() or min(self.lengths) <= 0:
                raise ValueError("Link lengths must be finite and strictly positive")
        else:
            if not self.rows or any(len(row) != 4 for row in self.rows) or not np.isfinite(self.rows).all():
                raise ValueError("DH rows must contain finite a, d, alpha_deg, angle_offset_deg values")
            if self.convention not in ("modified","standard"):
                raise ValueError("DH convention must be modified or standard")
        fixed_transform(self.base_xyz,self.base_rpy_deg)
        fixed_transform(self.tool_xyz,self.tool_rpy_deg)
        if self.position_bound <= 0:
            raise ValueError("The geometry must have a positive position bound")

    @property
    def n_joints(self):
        return len(self.lengths) if self.kind == "yaw_pitch" else len(self.rows)

    @property
    def position_bound(self):
        # Triangle inequality, valid for either DH convention at every angle.
        chain = sum(self.lengths) if self.kind == "yaw_pitch" else sum(math.hypot(a,d) for a,d,_,_ in self.rows)
        return float(np.linalg.norm(self.base_xyz) + chain + np.linalg.norm(self.tool_xyz))

    @classmethod
    def unit_arm(cls, n_joints=2):
        if not isinstance(n_joints,int) or isinstance(n_joints,bool) or n_joints < 1:
            raise ValueError("Joint count must be a positive integer")
        return cls(lengths=(1.0,)*n_joints)

    @classmethod
    def from_dict(cls, data):
        allowed={"name","kind","lengths","rows","convention","base_xyz","base_rpy_deg",
                 "tool_xyz","tool_rpy_deg","description","source"}
        unknown=set(data)-allowed
        if unknown:
            raise ValueError("Unknown robot fields: "+", ".join(sorted(unknown)))
        values={key:value for key,value in data.items() if key in allowed-{"description","source"}}
        for field in ("lengths","base_xyz","base_rpy_deg","tool_xyz","tool_rpy_deg"):
            if field in values:
                values[field]=tuple(values[field])
        if "rows" in values:
            values["rows"]=tuple(tuple(row) for row in values["rows"])
        if values.get("kind") == "dh":
            values.setdefault("lengths",())  # DH geometry uses rows, not unit-link lengths.
        return cls(**values)

    @classmethod
    def from_file(cls, path):
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8-sig")))

    def to_dict(self):
        return {key:getattr(self,key) for key in self.__dataclass_fields__}

    def _validate_angles(self, angles):
        q=np.asarray(angles,dtype=float)
        if q.shape[-1:] != (self.n_joints,) or not np.isfinite(q).all():
            raise ValueError(f"Expected {self.n_joints} finite joint angles")
        return q

    def transforms(self, angles):
        """Vectorized FK transforms for one pose or a batch (..., joint_count).

        No joint limits are imposed. Every angle is periodic modulo 2*pi.
        The last transform includes the fixed tool pose. Orientation is
        available to future applications, but the present IK predicate uses
        only endpoint position.
        """
        q=self._validate_angles(angles)
        shape=q.shape[:-1]
        t=np.broadcast_to(fixed_transform(self.base_xyz,self.base_rpy_deg),shape+(4,4)).copy()
        if self.kind == "yaw_pitch":
            # Base yaw rotates about world/base +z; its first link remains
            # vertical. Pitch angles accumulate above that first link.
            yaw=q[...,0]
            pitch=np.sum(q[...,1:],axis=-1)
            radial=np.zeros(shape)
            height=np.full(shape,self.lengths[0],dtype=float)
            cumulative=np.zeros(shape)
            for j in range(1,self.n_joints):
                cumulative+=q[...,j]
                radial+=self.lengths[j]*np.sin(cumulative)
                height+=self.lengths[j]*np.cos(cumulative)
            cy,sy,cp,sp=np.cos(yaw),np.sin(yaw),np.cos(pitch),np.sin(pitch)
            local=np.broadcast_to(np.eye(4),shape+(4,4)).copy()
            # Rz(yaw) Ry(cumulative pitch), and its chain endpoint.
            local[...,:3,:3]=np.stack((cy*cp,-sy,cy*sp,sy*cp,cy,sy*sp,-sp,np.zeros(shape),cp),axis=-1).reshape(shape+(3,3))
            local[...,:3,3]=np.stack((radial*cy,radial*sy,height),axis=-1)
            t=t@local
        else:
            for j,(a,d,alpha_deg,offset_deg) in enumerate(self.rows):
                theta=q[...,j]+math.radians(offset_deg)
                c,s=np.cos(theta),np.sin(theta)
                ca,sa=math.cos(math.radians(alpha_deg)),math.sin(math.radians(alpha_deg))
                row=np.broadcast_to(np.eye(4),shape+(4,4)).copy()
                if self.convention == "modified":
                    entries=(c,-s,np.zeros(shape),np.full(shape,a),
                             s*ca,c*ca,np.full(shape,-sa),np.full(shape,-d*sa),
                             s*sa,c*sa,np.full(shape,ca),np.full(shape,d*ca))
                else:
                    entries=(c,-s*ca,s*sa,a*c,s,c*ca,-c*sa,a*s,
                             np.zeros(shape),np.full(shape,sa),np.full(shape,ca),np.full(shape,d))
                row[...,:3,:]=np.stack(entries,axis=-1).reshape(shape+(3,4))
                t=t@row
        return t@fixed_transform(self.tool_xyz,self.tool_rpy_deg)

    def fk(self, angles):
        return self.transforms(angles)[...,:3,3]

    def frame_points(self, angles):
        """Frame-origin polyline for plotting; not a collision model or mesh."""
        q=self._validate_angles(angles)
        if q.ndim != 1:
            raise ValueError("frame_points takes one joint-angle vector")
        t=fixed_transform(self.base_xyz,self.base_rpy_deg)
        points=[t[:3,3].copy()]
        if self.kind == "yaw_pitch":
            yaw=q[0]
            t[:3,:3]=t[:3,:3]@rotation("z",yaw)
            for j,length in enumerate(self.lengths):
                if j:
                    t[:3,:3]=t[:3,:3]@rotation("y",q[j])
                t[:3,3]+=t[:3,:3]@np.array([0,0,length])
                points.append(t[:3,3].copy())
        else:
            # Compose explicit elementary transforms independently of the
            # vectorized closed-form DH matrices above.
            for theta,(a,d,alpha,offset) in zip(q,self.rows):
                tx=fixed_transform((a,0,0))
                tz=fixed_transform((0,0,d))
                rx=np.eye(4); rx[:3,:3]=rotation("x",math.radians(alpha))
                rz=np.eye(4); rz[:3,:3]=rotation("z",theta+math.radians(offset))
                t=t@(tx@rx@rz@tz if self.convention == "modified" else rz@tz@tx@rx)
                points.append(t[:3,3].copy())
        points.append((t@fixed_transform(self.tool_xyz,self.tool_rpy_deg))[:3,3])
        return np.asarray(points)
