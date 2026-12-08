"""Live multi-destination allocation planner."""
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QFormLayout,QLabel,QLineEdit,
    QComboBox,QTableWidget,QTableWidgetItem,QPushButton,QHeaderView,QPlainTextEdit,
    QApplication,QFileDialog,QMessageBox,QAbstractItemView)
from ..core.allocation import Stock, Destination, plan, optimize
from ..core.allocation_export import records, copy_text, write_allocation

class AllocationDialog(QDialog):
    def __init__(self, summary, volume, metadata, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Cell culture allocation planner")
        self.resize(1060,760)
        self.summary,self.metadata=summary,dict(metadata)
        self.rows=[]
        self.current_plan=None
        self.current_recommendation=None
        self.volume=QLineEdit(str(volume))
        self.reserve=QLineEdit("0")
        self.basis=QComboBox()
        if summary.live_per_ml is not None:
            self.basis.addItem("Viable cells","live")
        self.basis.addItem("Total cells","total")
        self.stock_label=QLabel()
        self.stock_label.setWordWrap(True)
        self.reserve.setEnabled(summary.live_per_ml is not None)
        form=QFormLayout()
        form.addRow("Total original suspension (mL)",self.volume)
        form.addRow("Allocation basis",self.basis)
        form.addRow("Minimum viable cells to retain for original flask",self.reserve)
        form.addRow(self.stock_label)
        layout=QVBoxLayout(self)
        layout.addLayout(form)
        self.table=QTableWidget(0,5)
        self.table.setHorizontalHeaderLabels(["Destination","Number","Cells each","Volume each (see units)","Overage %"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        layout.addWidget(self.table,2)
        buttons=QHBoxLayout()
        for kind,label in [("plate","+ Plate / wells"),("flask","+ Planned flasks"),("cryo","+ Cryovials")]:
            b=QPushButton(label)
            b.clicked.connect(lambda checked=False,k=kind:self.add_row(k))
            buttons.addWidget(b)
            if kind=="cryo" and summary.live_per_ml is None:
                b.setEnabled(False)
                b.setToolTip("Cryopreservation planning requires a viable-cell measurement.")
        remove=QPushButton("Remove selected row")
        remove.clicked.connect(self.remove_row)
        buttons.addWidget(remove)
        layout.addLayout(buttons)
        note=QLabel("Plate volumes in µL per well; flask and cryovial volumes in mL each. Cryovials always use viable cells. "
                    "Enter scientific notation for cells. Select a plate to optimize it; all other rows are fixed.")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.status=QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.output=QPlainTextEdit()
        self.output.setReadOnly(True)
        layout.addWidget(self.output,3)
        bottom=QHBoxLayout()
        self.copy=QPushButton("Copy complete plan")
        self.copy.clicked.connect(lambda:QApplication.clipboard().setText(self.output.toPlainText()))
        self.export=QPushButton("Export allocation (Excel / CSV / PDF)")
        self.export.clicked.connect(self.save)
        self.apply=QPushButton("Apply recommended well count")
        self.apply.clicked.connect(self.apply_recommendation)
        close=QPushButton("Close")
        close.clicked.connect(self.accept)
        for w in (self.copy,self.export,self.apply,close):
            bottom.addWidget(w)
        layout.addLayout(bottom)
        self.table.itemChanged.connect(self.refresh)
        self.table.itemSelectionChanged.connect(self.refresh)
        self.volume.textChanged.connect(self.refresh)
        self.reserve.textChanged.connect(self.refresh)
        self.basis.currentIndexChanged.connect(self.refresh)
        self.add_row("plate")

    def add_row(self,kind):
        values={"plate":("Plate (µL/well)","48","250000","200","0"),
                "flask":("Flask (mL/flask)","1","1000000","5","0"),
                "cryo":("Cryovial (mL/vial)","1","6750000","1","0")}[kind]
        i=self.table.rowCount()
        self.table.blockSignals(True)
        self.table.insertRow(i)
        self.rows.append(kind)
        for j,v in enumerate(values):
            item=QTableWidgetItem(v)
            if j==0 or (kind=="cryo" and j==4):
                from PySide6.QtCore import Qt
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(i,j,item)
        self.table.blockSignals(False)
        self.table.selectRow(i)
        self.refresh()

    def remove_row(self):
        i=self.table.currentRow()
        if i>=0:
            self.table.blockSignals(True)
            self.rows.pop(i)
            self.table.removeRow(i)
            self.table.blockSignals(False)
            self.refresh()

    def destinations(self):
        out=[]
        for i,k in enumerate(self.rows):
            v=[self.table.item(i,j).text() for j in range(1,5)]
            n=int(v[0])
            out.append(Destination(k,n,float(v[1]),float(v[2])/(1000 if k=="plate" else 1),float(v[3])))
        return out

    def refresh(self,*_):
        self.current_plan=self.current_recommendation=None
        for b in (self.copy,self.export,self.apply):
            b.setEnabled(False)
        try:
            stock=Stock(self.summary.concentration_per_ml,self.summary.live_per_ml,float(self.volume.text()),self.basis.currentData())
            self.stock_label.setText(f"Stock: {stock.concentration:.6g} cells/mL ({stock.basis}); "
                                     f"{stock.total*stock.volume:,.0f} total cells"
                                     + (f"; {stock.live*stock.volume:,.0f} viable cells" if stock.live is not None else ""))
            ds=self.destinations()
            p=plan(stock,ds,float(self.reserve.text()))
            i=self.table.currentRow()
            r=optimize(stock,ds,i,p.reserve_live) if 0<=i<len(ds) and ds[i].kind=="plate" else None
        except (ValueError,OverflowError) as e:
            self.status.setText("Invalid input: "+str(e))
            self.output.clear()
            return
        self.current_plan,self.current_recommendation=p,r
        self.status.setText(f"{p.status} | stock required {p.required_ml:.6g} mL | "
                            f"remaining {p.remaining_ml:.6g} mL | deficit incl. reserve {p.volume_deficit:.6g} mL")
        self.status.setStyleSheet("color: #16803c" if p.feasible else "color: #b45309")
        self.output.setPlainText(copy_text(records(p,self.metadata,r)))
        self.copy.setEnabled(True)
        self.export.setEnabled(True)
        self.apply.setEnabled(bool(r and r.revised and r.revised.feasible and r.recommended!=r.requested))

    def apply_recommendation(self):
        r=self.current_recommendation
        if r and r.revised and r.revised.feasible:
            self.table.item(self.table.currentRow(),1).setText(str(r.recommended))

    def save(self):
        if self.current_plan is None:
            return
        path,fmt=QFileDialog.getSaveFileName(self,"Export allocation","foscount_allocation.xlsx",
                                             "Excel (*.xlsx);;CSV (*.csv);;PDF (*.pdf)")
        if not path:
            return
        from pathlib import Path
        if not Path(path).suffix:
            path += ".pdf" if "pdf" in fmt.lower() else ".csv" if "csv" in fmt.lower() else ".xlsx"
        try:
            write_allocation(records(self.current_plan,self.metadata,self.current_recommendation),path)
        except Exception as e:
            QMessageBox.critical(self,"Export allocation",str(e))
