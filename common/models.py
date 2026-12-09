from datetime import datetime
from uuid import UUID
from sqlalchemy import BigInteger, Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

class Base(DeclarativeBase):
    pass

class Device(Base):
    __tablename__ = 'devices'
    id: Mapped[int] = mapped_column(primary_key=True)
    device_id: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(255))
    mqtt_status: Mapped[str] = mapped_column(String(16), default='offline')
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_fresh_measurement_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_rssi: Mapped[int | None] = mapped_column(Integer)
    sensor_error: Mapped[bool] = mapped_column(Boolean, default=False)
    verified_since_start: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

class Measurement(Base):
    __tablename__ = 'measurements'
    __table_args__ = (UniqueConstraint('device_id', 'measurement_id'), Index('ix_measurements_device_measured', 'device_id', 'measured_at'), Index('ix_measurements_received', 'received_at'))
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    device_id: Mapped[int] = mapped_column(ForeignKey('devices.id', ondelete='CASCADE'))
    measurement_id: Mapped[UUID] = mapped_column()
    temperature: Mapped[float | None] = mapped_column(Float)
    humidity: Mapped[float | None] = mapped_column(Float)
    rssi: Mapped[int] = mapped_column(Integer)
    measured_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

class User(Base):
    __tablename__ = 'users'
    id: Mapped[int] = mapped_column(primary_key=True)
    telegram_id: Mapped[int] = mapped_column(BigInteger, unique=True)
    username: Mapped[str | None] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(16), default='user')
    is_active: Mapped[bool] = mapped_column(Boolean, default=False)
    notifications_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    repeat_notifications_enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default='true')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

class UserDevice(Base):
    __tablename__ = 'user_devices'
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'), primary_key=True)
    device_id: Mapped[int] = mapped_column(ForeignKey('devices.id', ondelete='CASCADE'), primary_key=True)

class Threshold(Base):
    __tablename__ = 'thresholds'
    id: Mapped[int] = mapped_column(primary_key=True)
    device_id: Mapped[int] = mapped_column(ForeignKey('devices.id', ondelete='CASCADE'), unique=True)
    temperature_min: Mapped[float] = mapped_column(Float, default=15)
    temperature_max: Mapped[float] = mapped_column(Float, default=35)
    humidity_min: Mapped[float] = mapped_column(Float, default=30)
    humidity_max: Mapped[float] = mapped_column(Float, default=90)
    temperature_hysteresis: Mapped[float] = mapped_column(Float, default=1)
    humidity_hysteresis: Mapped[float] = mapped_column(Float, default=3)
    alert_delay_seconds: Mapped[int] = mapped_column(Integer, default=60)
    repeat_interval_seconds: Mapped[int] = mapped_column(Integer, default=1800)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

class Alert(Base):
    __tablename__ = 'alerts'
    id: Mapped[int] = mapped_column(primary_key=True)
    device_id: Mapped[int] = mapped_column(ForeignKey('devices.id', ondelete='CASCADE'))
    alert_type: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16))
    triggered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_notification_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    repeat_count: Mapped[int] = mapped_column(Integer, default=0, server_default='0')
    trigger_value: Mapped[float | None] = mapped_column(Float)
    threshold_value: Mapped[float | None] = mapped_column(Float)
    __table_args__ = (Index('ix_alerts_device_status', 'device_id', 'status'),)

class Notification(Base):
    __tablename__ = 'notification_queue'
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'))
    device_id: Mapped[int] = mapped_column(ForeignKey('devices.id', ondelete='CASCADE'))
    alert_id: Mapped[int | None] = mapped_column(ForeignKey('alerts.id', ondelete='SET NULL'))
    message: Mapped[str] = mapped_column(Text)
    is_repeat: Mapped[bool] = mapped_column(Boolean, default=False, server_default='false')
    status: Mapped[str] = mapped_column(String(16), default='pending')
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    __table_args__ = (Index('ix_notification_ready', 'status', 'next_attempt_at'),)
