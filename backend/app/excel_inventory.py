"""Excel adapter for the existing revisioned and store-scoped stock snapshot."""
import base64, binascii, csv, io, zipfile
from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

MAX_BYTES=2*1024*1024
MAX_ROWS=5000
HEADERS=['sku','name','brand','pack','category','mrp_rupees','price_rupees','stock','image_url','description']
CSV_HEADERS=['sku','name','brand','pack','category','mrp_paise','price_paise','stock','image_url','description']

def template():
    book=Workbook(); sheet=book.active; sheet.title='Products'; sheet.append(HEADERS)
    sheet.freeze_panes='A2'; sheet.auto_filter.ref='A1:J1'
    for col,width in enumerate([20,36,25,15,24,18,18,12,55,55],1):
        sheet.column_dimensions[get_column_letter(col)].width=width
        cell=sheet.cell(1,col);cell.font=Font(bold=True,color='FFFFFF');cell.fill=PatternFill('solid',fgColor='174D40')
    sheet.column_dimensions['A'].number_format='@'
    buf=io.BytesIO();book.save(buf);book.close();return buf.getvalue()

def paise(v):
    try:
        p=Decimal(str(v))*100
        if not p.is_finite() or p!=p.to_integral_value() or not 0<p<=100000000:raise ValueError('Price must be positive rupees with at most two decimal places.')
        return str(int(p))
    except (InvalidOperation,TypeError):raise ValueError('Invalid rupee price.') from None

def stock(v):
    try:
        q=Decimal(str(v))
        if not q.is_finite() or q!=q.to_integral_value() or not 0<=q<=99999:raise ValueError('Stock must be a whole number from 0 to 99999.')
        return str(int(q))
    except (InvalidOperation,TypeError):raise ValueError('Invalid stock quantity.') from None

def convert(encoded):
    try: raw=base64.b64decode(encoded,validate=True)
    except (binascii.Error,ValueError):raise ValueError('Invalid Excel upload.') from None
    if not raw or len(raw)>MAX_BYTES:raise ValueError('Excel file must be at most 2 MB.')
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            infos=z.infolist()
            if len(infos)>150 or sum(x.file_size for x in infos)>20*1024*1024 or any(x.file_size>10*1024*1024 or x.flag_bits&1 for x in infos):raise ValueError('Workbook is too complex or encrypted.')
            if any('vbaProject' in x.filename or 'externalLinks/' in x.filename for x in infos):raise ValueError('Macros and external links are not accepted.')
            for x in infos:
                if x.filename.endswith(('.xml','.rels')):
                    data=z.read(x)
                    if b'<!DOCTYPE' in data.upper() or b'<!ENTITY' in data.upper(): raise ValueError('Unsupported workbook XML.')
        book=load_workbook(io.BytesIO(raw),read_only=True,data_only=False,keep_links=False)
    except (zipfile.BadZipFile,OSError,KeyError,TypeError,ValueError):raise ValueError('Invalid or unsupported .xlsx workbook.') from None
    try:
        if 'Products' not in book.sheetnames:raise ValueError('Use the Products worksheet from the template.')
        sheet=book['Products']; max_col=sheet.max_column; max_row=sheet.max_row
        if max_col is None or max_row is None or max_col!=len(HEADERS) or max_row>MAX_ROWS+1:raise ValueError('Use the template columns and at most 5,000 product rows.')
        rows=sheet.iter_rows(min_row=1,max_row=max_row,max_col=max_col)
        header=next(rows,None)
        if not header or [str(x.value or '').strip() for x in header]!=HEADERS:raise ValueError('Excel column headers do not match the template.')
        out=io.StringIO(); writer=csv.writer(out);writer.writerow(CSV_HEADERS);count=0;seen=set()
        for index,cells in enumerate(rows,2):
            if all(x.value is None for x in cells):continue
            if any(x.data_type in ('f','e') for x in cells):raise ValueError(f'Row {index}: formulas and spreadsheet errors are not accepted.')
            values=[x.value for x in cells]
            try:
                fields=[str(v).strip() if v is not None else '' for v in values[:5]]
                if not all(fields):raise ValueError('SKU, name, brand, pack and category required.')
                if not isinstance(values[0],str):raise ValueError('Format SKU as text to preserve leading zeros.')
                if any(len(f)>300 for f in fields):raise ValueError('Text fields must be at most 300 characters.')
                if fields[0] in seen:raise ValueError('Duplicate SKU.')
                seen.add(fields[0])
                mrp,price=paise(values[5]),paise(values[6])
                if int(price)>int(mrp):raise ValueError('Selling price exceeds MRP.')
                image,description=[str(v).strip() if v is not None else '' for v in values[8:]]
                if image:
                    u=urlsplit(image)
                    if u.scheme!='https' or not u.hostname or u.username or u.password or len(image)>2000:raise ValueError('Use an authorized HTTPS image URL or leave blank.')
                writer.writerow(fields+[mrp,price,stock(values[7]),image,description])
            except ValueError as e:raise ValueError(f'Row {index}: {e}') from None
            count+=1
        if not count:raise ValueError('Workbook contains no products.')
        return out.getvalue()
    finally:book.close()
