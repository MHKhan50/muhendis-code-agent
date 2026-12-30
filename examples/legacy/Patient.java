import javax.persistence.Entity;
import javax.persistence.Id;

@Entity
public class Patient {
    @Id Long id;
    Integer visits = new Integer(0);
}
